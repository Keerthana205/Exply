import asyncio
from typing import Any

from fastapi import APIRouter, Depends

from app.ai.gemini_client import AIClient, GeminiClient
from app.ai.schemas import ExplainRequest
from app.auth import AuthenticatedUser, require_user
from app.config import Settings, get_settings
from app.errors import AppError
from app.repo.supabase_client import SupabaseClient
from app.routes.health import get_supabase_client
from app.services.teaching import (
    RateLimiter,
    SupabaseRateLimiter,
    UserRateLimiter,
    explain_code_with_repair,
    validate_code_limits,
)

router = APIRouter(prefix="/v1")

_rate_limiter = UserRateLimiter(
    max_calls=get_settings().ai_rpm_limit,
    daily_limit=get_settings().ai_daily_limit,
)


_ai_client_cache: dict[tuple[str, str, float], GeminiClient] = {}


def get_ai_client(settings: Settings = Depends(get_settings)) -> AIClient:
    key = (settings.gemini_api_key, settings.gemini_model, settings.ai_timeout_seconds)
    client = _ai_client_cache.get(key)
    if client is None:
        client = GeminiClient(settings)
        _ai_client_cache[key] = client
    return client


def get_rate_limiter(
    settings: Settings = Depends(get_settings),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> RateLimiter:
    return SupabaseRateLimiter(
        supabase=supabase,
        max_calls=settings.ai_rpm_limit,
        daily_limit=settings.ai_daily_limit,
    )


@router.post("/explain")
async def explain_code(
    body: ExplainRequest,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
    ai: AIClient = Depends(get_ai_client),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> dict[str, Any]:
    validate_code_limits(body.code)
    await limiter.check_async(user.user_id)

    session: dict[str, Any] | None = None
    if body.session_id:
        session = await supabase.get_session(user.user_id, user.token, body.session_id)
        if session is None:
            raise AppError(404, "NOT_FOUND", "Couldn't find that chat. It may have been deleted.")

    explanation, fallback_msg, valid = await asyncio.to_thread(
        explain_code_with_repair, ai, body, depth="detailed"
    )

    if not valid or explanation is None:
        return {
            "session_id": str(session["id"]) if session is not None else None,
            "explanation": None,
            "fallback": True,
            "message": fallback_msg,
        }

    created_new_session = False
    if session is None:
        session = await supabase.create_session(
            user_id=user.user_id,
            kind="explain",
            title=f"Explain {body.file_name}",
            code_context=body.code,
        )
        created_new_session = True

    session_id = str(session["id"])
    try:
        await supabase.add_message(
            user_id=user.user_id,
            session_id=session_id,
            role="user",
            content={
                "text": body.question or f"Explain {body.file_name}",
                "start_line": body.start_line,
            },
        )
        assistant_msg = await supabase.add_message(
            user_id=user.user_id,
            session_id=session_id,
            role="assistant",
            content={**explanation.model_dump(), "prompt_version": "explain_v1"},
        )
    except Exception:
        if created_new_session:
            await supabase.delete_session(user.user_id, session_id)
        raise
    source_id = str(assistant_msg.get("id") or session_id)
    for concept_code in explanation.concept_codes:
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
        "explanation": explanation.model_dump(),
        "fallback": False,
    }
