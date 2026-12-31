import asyncio
import logging
import random
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

from app.ai.gemini_client import AIClient
from app.ai.schemas import ALLOWED_CONCEPT_SET, AttemptRequest, ExerciseRequest
from app.ai.validator import parse_and_validate_exercise
from app.auth import AuthenticatedUser, require_user
from app.errors import AppError
from app.evaluate.evaluator import evaluate_attempt
from app.learner.service import recompute_and_persist_learner_state
from app.repo.supabase_client import SupabaseClient
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import RateLimiter

router = APIRouter(prefix="/v1")
logger = logging.getLogger("exply")

PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "exercise_v1.txt"


def _strip_key(exercise: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": exercise["id"],
        "concept_code": exercise["concept_code"],
        "type": exercise["type"],
        "difficulty": exercise["difficulty"],
        "prompt": exercise["prompt"],
        "source": exercise.get("source", "seed"),
    }


def _pick_seed(
    seeds: list[dict[str, Any]],
    exclude_ids: set[str],
) -> dict[str, Any] | None:
    if not seeds:
        return None
    fresh = [s for s in seeds if s["id"] not in exclude_ids]
    pool = fresh if fresh else seeds
    return random.choice(pool)


@router.post("/exercises")
async def get_or_generate_exercise(
    body: ExerciseRequest,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
    ai: AIClient = Depends(get_ai_client),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> dict[str, Any]:
    if body.concept_code and body.concept_code not in ALLOWED_CONCEPT_SET:
        raise AppError(
            400, "BAD_REQUEST", "That topic isn't available. Please choose a topic from the list."
        )

    exclude_ids = set(body.exclude_ids)

    if body.source == "generated":
        await limiter.check_async(user.user_id)
        concept = body.concept_code or "variables_and_types"
        ex_type = body.type or "predict_output"
        difficulty = body.difficulty or 1
        system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
        user_prompt = (
            f"Concept: {concept}\n"
            f"Type: {ex_type}\n"
            f"Difficulty: {difficulty}\n"
        )
        try:
            full_prompt = f"{system_prompt}\n\n{user_prompt}"
            raw = await asyncio.to_thread(
                ai.generate_text, prompt=full_prompt, temperature=0.3
            )
            generated = parse_and_validate_exercise(raw)
            created = await supabase.create_exercise_with_key(
                owner_id=user.user_id,
                concept_code=generated.concept_code,
                exercise_type=generated.type,
                difficulty=generated.difficulty,
                prompt=dict(generated.prompt),
                answer_key=dict(generated.answer_key),
                source="generated",
            )
            return {
                "exercise": _strip_key(created),
                "reason": "Generated practice item.",
                "fallback": False,
            }
        except Exception as exc:
            logger.warning(
                "exercise_generation_fallback concept=%s type=%s error=%s",
                concept,
                ex_type,
                type(exc).__name__,
            )
            # T-08: invalid generated item or key -> discard and serve a curated item.
            seeds = await supabase.list_exercises(
                user_token=user.token,
                concept_code=body.concept_code,
                exercise_type=body.type,
                difficulty=body.difficulty,
                source="seed",
            )
            if not seeds:
                seeds = await supabase.list_exercises(
                    user_token=user.token,
                    concept_code=body.concept_code,
                    source="seed",
                )
            if not seeds:
                seeds = await supabase.list_exercises(user_token=user.token, source="seed")
            chosen = _pick_seed(seeds, exclude_ids)
            if chosen is None:
                raise AppError(
                    503,
                    "AI_INVALID_OUTPUT",
                    "Couldn't create an exercise right now, and there are no "
                    "Exercise library items for this topic yet. Try another topic.",
                ) from None
            return {
                "exercise": _strip_key(chosen),
                "reason": "Showing an exercise from the Exercise library instead.",
                "fallback": True,
            }

    # Curated source: match requested filters strictly; do not silently substitute unrelated items.
    seeds = await supabase.list_exercises(
        user_token=user.token,
        concept_code=body.concept_code,
        exercise_type=body.type,
        difficulty=body.difficulty,
        source="seed",
    )
    if not seeds and body.difficulty is not None:
        seeds = await supabase.list_exercises(
            user_token=user.token,
            concept_code=body.concept_code,
            exercise_type=body.type,
            source="seed",
        )

    chosen = _pick_seed(seeds, exclude_ids)
    if chosen is None:
        filters: list[str] = []
        if body.concept_code:
            filters.append(body.concept_code.replace("_", " "))
        if body.type:
            filters.append(body.type.replace("_", " "))
        label = " / ".join(filters) if filters else "this selection"
        raise AppError(
            404,
            "NOT_FOUND",
            f"No Exercise library items are available for {label}. "
            "Switch to AI-generated for a fresh exercise.",
        )

    reason_parts = ["Exercise library"]
    if body.concept_code:
        reason_parts.append(f"for {body.concept_code.replace('_', ' ')}")
    if body.type:
        reason_parts.append(f"({body.type.replace('_', ' ')})")
    return {
        "exercise": _strip_key(chosen),
        "reason": " ".join(reason_parts) + ".",
        "fallback": False,
    }


@router.post("/exercises/{exercise_id}/attempts")
async def submit_attempt(
    exercise_id: str,
    body: AttemptRequest,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
    ai: AIClient = Depends(get_ai_client),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> dict[str, Any]:
    # T-10: idempotent check first — duplicate submit returns existing attempt.
    existing = await supabase.get_attempt_by_idempotency_key(
        user_id=user.user_id,
        user_token=user.token,
        idempotency_key=body.idempotency_key,
    )
    if existing is not None:
        return {
            "attempt": existing,
            "duplicate": True,
        }

    exercise = await supabase.get_exercise(user.token, exercise_id)
    if exercise is None:
        raise AppError(404, "NOT_FOUND", "Couldn't find that exercise. Please start a new one.")

    answer_key = await supabase.get_exercise_key(exercise_id)
    if answer_key is None:
        raise AppError(
            500, "INTERNAL_ERROR", "This exercise isn't ready right now. Please try another one."
        )

    ex_type = str(exercise["type"])
    needs_ai = ex_type == "explain_code" or (
        ex_type == "fill_blank" and bool(answer_key.get("checklist"))
    )
    if needs_ai:
        await limiter.check_async(user.user_id)

    if needs_ai:
        result = await asyncio.to_thread(
            evaluate_attempt,
            exercise_type=ex_type,
            answer=body.answer,
            prompt=dict(exercise.get("prompt") or {}),
            answer_key=answer_key,
            ai=ai,
        )
    else:
        result = evaluate_attempt(
            exercise_type=ex_type,
            answer=body.answer,
            prompt=dict(exercise.get("prompt") or {}),
            answer_key=answer_key,
            ai=None,
        )

    if (
        result.evaluator == "ai_rubric"
        and not result.feedback.get("checklist")
    ):
        raise AppError(
            503,
            "AI_INVALID_OUTPUT",
            "Couldn't check your explanation right now. Please try again.",
        )

    hints = await supabase.list_hints(
        user_id=user.user_id,
        user_token=user.token,
        exercise_id=exercise_id,
    )
    max_hint_level = max((int(h["level"]) for h in hints), default=0)

    try:
        saved = await supabase.save_attempt(
            user_id=user.user_id,
            exercise_id=exercise_id,
            idempotency_key=body.idempotency_key,
            answer=body.answer,
            correct=result.correct,
            score=result.score,
            evaluator=result.evaluator,
            max_hint_level=max_hint_level,
            feedback=result.feedback,
        )
    except AppError as exc:
        if exc.status_code == 409 or exc.code == "CONFLICT":
            existing_after_conflict = await supabase.get_attempt_by_idempotency_key(
                user_id=user.user_id,
                user_token=user.token,
                idempotency_key=body.idempotency_key,
            )
            if existing_after_conflict is not None:
                return {
                    "attempt": existing_after_conflict,
                    "duplicate": True,
                }
        raise

    attempt_id = str(saved.get("id") or body.idempotency_key)
    await supabase.record_evidence(
        user_id=user.user_id,
        concept_code=str(exercise["concept_code"]),
        kind="attempt",
        source_id=attempt_id,
        weight=result.evidence_weight,
        success=result.correct,
        hint_level=max_hint_level,
        misconception_code=result.misconception_code,
        exercise_id=exercise_id,
    )

    try:
        await recompute_and_persist_learner_state(
            supabase, user.user_id, user.token
        )
    except Exception as exc:
        logger.warning("learner_recompute_skipped error=%s", type(exc).__name__)

    return {
        "attempt": saved,
        "duplicate": False,
    }
