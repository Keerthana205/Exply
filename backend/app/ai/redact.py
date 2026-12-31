import re

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Common API key prefixes (OpenAI, Gemini, Anthropic, Supabase, GitHub, AWS)
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsb_(?:publishable|secret)_[0-9A-Za-z\-_]{10,}\b"), "[REDACTED_SUPABASE_KEY]"),
    (re.compile(r"\bsk-[0-9A-Za-z\-_]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bgh[pousr]_[0-9A-Za-z]{20,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    # Bearer tokens
    (re.compile(r"(?i)(Bearer\s+)[0-9A-Za-z\-_.]{20,}"), r"\1[REDACTED_TOKEN]"),
    # Assignments like DB_PASSWORD = "...", client_secret: '...', {"password": "..."}
    (
        re.compile(
            r"(?i)((?:api_?key|secret|token|password|passwd)(?:_key)?"
            r"['\"]?\s*[:=]\s*)(['\"])([^'\"]{6,})\2"
        ),
        r"\1\2[REDACTED]\2",
    ),
]


def redact_secrets(text: str) -> str:
    """Mask common secret patterns before sending learner text to Gemini."""
    redacted = text
    for pattern, replacement in _PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted
