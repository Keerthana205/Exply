import math
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.ai.gemini_client import AIClient
from app.ai.redact import redact_secrets
from app.ai.schemas import (
    ALLOWED_CONCEPTS,
    MAX_CODE_CHARS,
    MAX_CODE_LINES,
    MAX_ERROR_CHARS,
    DebugOutput,
    DebugRequest,
    ExplainOutput,
    ExplainRequest,
    HintOutput,
    MentorOutput,
    MentorTurnRequest,
)
from app.ai.validator import (
    parse_and_validate_debug,
    parse_and_validate_explain,
    parse_and_validate_hint,
    parse_and_validate_mentor,
)
from app.errors import AppError
from app.services.traceback_parser import ParsedTraceback, truncate_error_text

PROMPTS_DIR = Path(__file__).resolve().parent.parent.parent / "prompts"

# Per-user limit: 10 AI calls per 60 seconds (PRD Section 15).
AI_RATE_LIMIT_MAX = 10
AI_RATE_LIMIT_WINDOW_S = 60.0


class UserRateLimiter:
    def __init__(
        self,
        max_calls: int = AI_RATE_LIMIT_MAX,
        window_seconds: float = AI_RATE_LIMIT_WINDOW_S,
        daily_limit: int = 30,
        daily_window_seconds: float = 86400.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_calls = max_calls
        self._window = window_seconds
        self._daily_limit = daily_limit
        self._daily_window = daily_window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._daily_hits: dict[str, deque[float]] = defaultdict(deque)

    @staticmethod
    def _prune_deque(bucket: deque[float], now: float, window: float) -> None:
        while bucket and now - bucket[0] >= window:
            bucket.popleft()

    @staticmethod
    def _remaining_seconds(bucket: deque[float], now: float, window: float) -> int:
        if not bucket:
            return 0
        remaining = window - (now - bucket[0])
        return max(1, math.ceil(remaining)) if remaining > 0 else 0

    def get_usage(self, user_id: str) -> dict[str, Any]:
        with self._lock:
            now = self._clock()
            bucket = self._hits.get(user_id)
            if bucket is not None:
                self._prune_deque(bucket, now, self._window)
                if not bucket:
                    self._hits.pop(user_id, None)
                    bucket = None

            daily_bucket = self._daily_hits.get(user_id)
            if daily_bucket is not None:
                self._prune_deque(daily_bucket, now, self._daily_window)
                if not daily_bucket:
                    self._daily_hits.pop(user_id, None)
                    daily_bucket = None

            return {
                "rpm_used": len(bucket) if bucket else 0,
                "rpm_limit": self._max_calls,
                "daily_used": len(daily_bucket) if daily_bucket else 0,
                "daily_limit": self._daily_limit,
                "resets_in_seconds": (
                    self._remaining_seconds(bucket, now, self._window)
                    if bucket
                    else 0
                ),
                "daily_resets_in_seconds": (
                    self._remaining_seconds(daily_bucket, now, self._daily_window)
                    if daily_bucket
                    else 0
                ),
            }

    def check(self, user_id: str) -> None:
        with self._lock:
            now = self._clock()
            bucket = self._hits[user_id]
            self._prune_deque(bucket, now, self._window)
            daily_bucket = self._daily_hits[user_id]
            self._prune_deque(daily_bucket, now, self._daily_window)

            minute_exhausted = len(bucket) >= self._max_calls
            daily_exhausted = len(daily_bucket) >= self._daily_limit

            if daily_exhausted:
                daily_wait = self._remaining_seconds(daily_bucket, now, self._daily_window)
                minute_wait = (
                    self._remaining_seconds(bucket, now, self._window)
                    if minute_exhausted
                    else 0
                )
                raise AppError(
                    429,
                    "AI_QUOTA",
                    "You've reached your AI usage limit. The Exercise library still works.",
                    retry_after=max(daily_wait, minute_wait),
                )

            if minute_exhausted:
                retry_after = self._remaining_seconds(bucket, now, self._window)
                raise AppError(
                    429,
                    "AI_QUOTA",
                    "You're sending requests too quickly. Wait a moment and try again.",
                    retry_after=retry_after,
                )

            bucket.append(now)
            daily_bucket.append(now)

    async def get_usage_async(self, user_id: str) -> dict[str, Any]:
        return self.get_usage(user_id)

    async def check_async(self, user_id: str) -> None:
        self.check(user_id)


class SupabaseRateLimiter:
    """Shared Supabase-backed rate limiter safe across serverless instances."""

    def __init__(
        self,
        supabase: Any,
        max_calls: int = AI_RATE_LIMIT_MAX,
        daily_limit: int = 30,
    ) -> None:
        self._supabase = supabase
        self._max_calls = max_calls
        self._daily_limit = daily_limit

    async def get_usage_async(self, user_id: str) -> dict[str, Any]:
        data = await self._supabase.get_ai_usage(
            user_id=user_id,
            daily_limit=self._daily_limit,
            rpm_limit=self._max_calls,
        )
        return {
            "rpm_used": int(data.get("rpm_used", 0)),
            "rpm_limit": int(data.get("rpm_limit", self._max_calls)),
            "daily_used": int(data.get("daily_used", 0)),
            "daily_limit": int(data.get("daily_limit", self._daily_limit)),
            "resets_in_seconds": int(data.get("resets_in_seconds", 0)),
            "daily_resets_in_seconds": int(data.get("daily_resets_in_seconds", 0)),
        }

    async def check_async(self, user_id: str) -> None:
        data = await self._supabase.check_and_consume_ai_quota(
            user_id=user_id,
            daily_limit=self._daily_limit,
            rpm_limit=self._max_calls,
        )
        if data.get("allowed") is True:
            return

        reason = str(data.get("reason") or "daily")
        raw_retry = data.get("retry_after", 0)
        retry_after = max(1, int(math.ceil(float(raw_retry)))) if raw_retry else 60
        if reason == "minute":
            raise AppError(
                429,
                "AI_QUOTA",
                "You're sending requests too quickly. Wait a moment and try again.",
                retry_after=retry_after,
            )
        raise AppError(
            429,
            "AI_QUOTA",
            "You've reached your AI usage limit. The Exercise library still works.",
            retry_after=retry_after,
        )


RateLimiter = UserRateLimiter | SupabaseRateLimiter


def _load_prompt(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def validate_code_limits(code: str) -> int:
    if len(code) > MAX_CODE_CHARS:
        raise AppError(
            413,
            "TOO_LARGE",
            f"That selection is too long (max {MAX_CODE_CHARS} characters). "
            "Try selecting a smaller part.",
        )
    lines = code.splitlines()
    if len(lines) > MAX_CODE_LINES:
        raise AppError(
            413,
            "TOO_LARGE",
            f"That selection is too long (max {MAX_CODE_LINES} lines). "
            "Try selecting fewer lines.",
        )
    return max(1, len(lines))


def format_numbered_code(code: str, start_line: int) -> str:
    return "\n".join(
        f"{start_line + idx}: {line}" for idx, line in enumerate(code.splitlines())
    )


def select_mentor_strategy(just_explain: bool, stuck_count: int) -> str:
    """Deterministic strategy selection (first match wins, PRD Section 15)."""
    if just_explain or stuck_count >= 2:
        return "explain_directly"
    return "ask_question"


def _format_history(messages: list[dict[str, Any]]) -> str:
    if not messages:
        return "(no previous turns)"
    selected: list[dict[str, Any]]
    if len(messages) <= 9:
        selected = messages
    else:
        selected = [messages[0], *messages[-8:]]
    parts: list[str] = []
    for msg in selected:
        role = msg.get("role", "user")
        content = msg.get("content", {})
        if isinstance(content, dict):
            text = content.get("message") or content.get("summary") or content.get("text") or ""
        else:
            text = str(content)
        parts.append(f"{role}: {redact_secrets(str(text))[:500]}")
    return "\n".join(parts)


def explain_code_with_repair(
    ai: AIClient,
    req: ExplainRequest,
    depth: str = "detailed",
) -> tuple[ExplainOutput | None, str, bool]:
    """Returns (output, raw_or_fallback_message, is_valid_evidence)."""
    line_count = validate_code_limits(req.code)
    end_line = req.start_line + line_count - 1
    redacted_code = redact_secrets(req.code)
    redacted_question = redact_secrets(req.question or "Explain this selection.")
    prompt = _load_prompt("explain_v1.txt").format(
        start_line=req.start_line,
        end_line=end_line,
        allowed_concepts=", ".join(ALLOWED_CONCEPTS),
        depth=depth,
        file_name=req.file_name,
        numbered_code=format_numbered_code(redacted_code, req.start_line),
        question=redacted_question,
    )

    raw = ai.generate_text(prompt, temperature=0.2)
    try:
        return parse_and_validate_explain(raw, req.start_line, end_line), "ok", True
    except ValueError as first_err:
        repair_prompt = (
            f"Your previous JSON output failed validation: {first_err}\n"
            f"Fix it and return ONLY valid JSON with all line numbers inside "
            f"{req.start_line} to {end_line} and concept_codes from "
            f"{', '.join(ALLOWED_CONCEPTS)}.\n\nPrevious output:\n{raw[:2000]}"
        )
        repaired = ai.generate_text(repair_prompt, temperature=0.1)
        try:
            return parse_and_validate_explain(repaired, req.start_line, end_line), "ok", True
        except ValueError:
            return (
                None,
                "Exply couldn't generate an explanation this time. Please try again.",
                False,
            )


def mentor_turn_with_repair(
    ai: AIClient,
    req: MentorTurnRequest,
    code_context: str | None,
    history: list[dict[str, Any]],
    strategy: str,
) -> tuple[MentorOutput | None, str, bool]:
    """Returns (output, raw_or_fallback_message, is_valid_evidence)."""
    if req.code:
        validate_code_limits(req.code)
    redacted_code = redact_secrets(code_context or req.code or "(no code provided)")
    redacted_message = redact_secrets(req.message)
    prompt = _load_prompt("mentor_v1.txt").format(
        strategy=strategy,
        allowed_concepts=", ".join(ALLOWED_CONCEPTS),
        code_context=redacted_code,
        history=_format_history(history),
        message=redacted_message,
    )

    raw = ai.generate_text(prompt, temperature=0.2)
    try:
        return parse_and_validate_mentor(raw), "ok", True
    except ValueError as first_err:
        repair_prompt = (
            f"Your previous JSON output failed validation: {first_err}\n"
            f"Return ONLY valid JSON matching the Mentor schema.\n\n"
            f"Previous output:\n{raw[:2000]}"
        )
        repaired = ai.generate_text(repair_prompt, temperature=0.1)
        try:
            return parse_and_validate_mentor(repaired), "ok", True
        except ValueError:
            return (
                None,
                "What is the first step you expect this Python code to perform?",
                False,
            )


def debug_error_with_repair(
    ai: AIClient,
    req: DebugRequest,
    parsed: ParsedTraceback,
) -> tuple[DebugOutput | None, str, bool]:
    """Returns (output, fallback_message, is_valid_evidence)."""
    if req.code_excerpt:
        validate_code_limits(req.code_excerpt)
    source_label = "Editor diagnostic" if req.source == "diagnostic" else "Runtime error"
    truncated_err = truncate_error_text(req.error_text, MAX_ERROR_CHARS)
    redacted_err = redact_secrets(truncated_err)
    redacted_code = (
        format_numbered_code(redact_secrets(req.code_excerpt), req.excerpt_start_line)
        if req.code_excerpt.strip()
        else "(no code excerpt provided)"
    )
    prompt = _load_prompt("debug_v1.txt").format(
        source_label=source_label,
        exception_type=parsed.exception_type or "unknown",
        parsed_line=str(parsed.line_number) if parsed.line_number else "unknown",
        allowed_concepts=", ".join(ALLOWED_CONCEPTS),
        error_text=redacted_err,
        numbered_code=redacted_code,
    )

    raw = ai.generate_text(prompt, temperature=0.2)
    try:
        output = parse_and_validate_debug(raw, suggested_concept=parsed.suggested_concept)
        if output.line is None and parsed.line_number is not None:
            output = output.model_copy(update={"line": parsed.line_number})
        return output, "ok", True
    except ValueError as first_err:
        repair_prompt = (
            f"Your previous JSON output failed validation: {first_err}\n"
            f"Return ONLY valid JSON matching the Debug schema.\n\n"
            f"Previous output:\n{raw[:2000]}"
        )
        repaired = ai.generate_text(repair_prompt, temperature=0.1)
        try:
            output = parse_and_validate_debug(
                repaired, suggested_concept=parsed.suggested_concept
            )
            if output.line is None and parsed.line_number is not None:
                output = output.model_copy(update={"line": parsed.line_number})
            return output, "ok", True
        except ValueError:
            return (
                None,
                "Exply couldn't analyse this error right now. Please try again.",
                False,
            )


def generate_hint_with_repair(
    ai: AIClient,
    level: int,
    context_text: str,
    previous_hints: list[dict[str, Any]],
) -> tuple[HintOutput | None, str, bool]:
    prev_text = (
        "\n".join(f"Level {h['level']}: {h['content']}" for h in previous_hints)
        if previous_hints
        else "(none yet)"
    )
    prompt = _load_prompt("hint_v1.txt").format(
        level=level,
        context=redact_secrets(context_text)[:4000],
        previous_hints=prev_text[:2000],
    )
    raw = ai.generate_text(prompt, temperature=0.2)
    try:
        return parse_and_validate_hint(raw, level), "ok", True
    except ValueError as first_err:
        repair_prompt = (
            f"Your previous JSON output failed validation: {first_err}\n"
            f"Return ONLY valid JSON with level={level} and a short content string.\n\n"
            f"Previous output:\n{raw[:2000]}"
        )
        repaired = ai.generate_text(repair_prompt, temperature=0.1)
        try:
            return parse_and_validate_hint(repaired, level), "ok", True
        except ValueError:
            return (
                None,
                "What value or line in your code runs right before things go wrong?",
                False,
            )
