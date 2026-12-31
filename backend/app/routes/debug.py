import asyncio
from typing import Any

from fastapi import APIRouter, Depends

from app.ai.gemini_client import AIClient
from app.ai.schemas import DebugRequest
from app.auth import AuthenticatedUser, require_user
from app.errors import AppError
from app.repo.supabase_client import SupabaseClient
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import (
    RateLimiter,
    debug_error_with_repair,
    validate_code_limits,
)
from app.services.traceback_parser import parse_traceback

router = APIRouter(prefix="/v1")


@router.post("/debug")
async def debug_error(
    body: DebugRequest,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
    ai: AIClient = Depends(get_ai_client),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> dict[str, Any]:
    if body.code_excerpt:
        validate_code_limits(body.code_excerpt)
    await limiter.check_async(user.user_id)

    parsed = parse_traceback(body.error_text)
    source_label = "Editor diagnostic" if body.source == "diagnostic" else "Runtime error"

    session: dict[str, Any] | None = None
    if body.session_id:
        session = await supabase.get_session(user.user_id, user.token, body.session_id)
        if session is None:
            raise AppError(404, "NOT_FOUND", "Couldn't find that chat. It may have been deleted.")

    diagnosis, fallback_msg, valid = await asyncio.to_thread(
        debug_error_with_repair, ai, body, parsed
    )

    if not valid or diagnosis is None:
        return {
            "session_id": str(session["id"]) if session is not None else None,
            "source_label": source_label,
            "diagnosis": None,
            "fallback": True,
            "message": fallback_msg,
        }

    created_new_session = False
    if session is None:
        title_suffix = parsed.exception_type or source_label
        session = await supabase.create_session(
            user_id=user.user_id,
            kind="debug",
            title=f"Debug: {title_suffix}",
            code_context=body.code_excerpt or None,
        )
        created_new_session = True

    session_id = str(session["id"])
    try:
        await supabase.add_message(
            user_id=user.user_id,
            session_id=session_id,
            role="user",
            content={
                "text": body.error_text[:1000],
                "source": body.source,
                "source_label": source_label,
            },
        )
        assistant_msg = await supabase.add_message(
            user_id=user.user_id,
            session_id=session_id,
            role="assistant",
            content={
                **diagnosis.model_dump(),
                "source_label": source_label,
                "prompt_version": "debug_v1",
            },
        )
    except Exception:
        if created_new_session:
            await supabase.delete_session(user.user_id, session_id)
        raise

    source_id = str(assistant_msg.get("id") or session_id)
    for concept_code in diagnosis.concept_codes:
        await supabase.record_evidence(
            user_id=user.user_id,
            concept_code=concept_code,
            kind="exposure",
            source_id=source_id,
            weight=0.0,
            hint_level=0,
        )

    return {
        "session_id": session_id,
        "source_label": source_label,
        "diagnosis": diagnosis.model_dump(),
        "fallback": False,
    }
