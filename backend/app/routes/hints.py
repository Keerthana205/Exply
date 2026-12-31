import asyncio
from typing import Any

from fastapi import APIRouter, Depends

from app.ai.gemini_client import AIClient
from app.ai.schemas import HintRequest
from app.auth import AuthenticatedUser, require_user
from app.errors import AppError
from app.learner.service import get_prompt_learner_context
from app.repo.supabase_client import SupabaseClient
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import RateLimiter, generate_hint_with_repair

router = APIRouter(prefix="/v1")

MAX_HINT_LEVEL = 5


@router.post("/hints")
async def next_hint(
    body: HintRequest,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
    ai: AIClient = Depends(get_ai_client),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> dict[str, Any]:
    if bool(body.session_id) == bool(body.exercise_id):
        raise AppError(
            400,
            "BAD_REQUEST",
            "Couldn't load a hint for this item. Please reopen it and try again.",
        )

    context_text = ""
    if body.session_id:
        session = await supabase.get_session(user.user_id, user.token, body.session_id)
        if session is None:
            raise AppError(404, "NOT_FOUND", "Couldn't find that chat. It may have been deleted.")
        context_text = str(session.get("code_context") or session.get("title") or "")
        messages = await supabase.list_messages(user.user_id, user.token, body.session_id)
        if messages:
            last_msg = messages[-1].get("content", {})
            if isinstance(last_msg, dict):
                extra = (
                    last_msg.get("likely_cause")
                    or last_msg.get("message")
                    or last_msg.get("summary")
                    or last_msg.get("text")
                    or ""
                )
                context_text = f"{context_text}\n{extra}".strip()

    existing = await supabase.list_hints(
        user_id=user.user_id,
        user_token=user.token,
        session_id=body.session_id,
        exercise_id=body.exercise_id,
    )
    highest = max((int(h["level"]) for h in existing), default=0)
    expected = highest + 1

    if highest >= MAX_HINT_LEVEL:
        raise AppError(409, "CONFLICT", "You've already seen all 5 hints for this step.")

    if body.expected_level != expected:
        raise AppError(
            409,
            "CONFLICT",
            "Hints open one step at a time. Please ask for the next hint.",
        )

    if expected == MAX_HINT_LEVEL and not body.confirm_full:
        raise AppError(
            400,
            "BAD_REQUEST",
            "Hint 5 shows the full answer. Confirm if you'd like to see it.",
        )

    await limiter.check_async(user.user_id)

    learner_ctx = await get_prompt_learner_context(
        supabase, user.user_id, user.token
    )
    full_context = (
        f"{context_text}\n\n{learner_ctx}".strip()
        if learner_ctx
        else (context_text or "Python learning task")
    )

    hint_out, fallback_msg, valid = await asyncio.to_thread(
        generate_hint_with_repair,
        ai=ai,
        level=expected,
        context_text=full_context,
        previous_hints=existing,
    )
    content = hint_out.content if (valid and hint_out is not None) else fallback_msg

    if valid and hint_out is not None:
        await supabase.save_hint(
            user_id=user.user_id,
            level=expected,
            content=content,
            session_id=body.session_id,
            exercise_id=body.exercise_id,
        )

    return {
        "level": expected,
        "content": content,
        "max_level": MAX_HINT_LEVEL,
        "fallback": not valid,
    }
