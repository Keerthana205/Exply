import asyncio
from typing import Any

from fastapi import APIRouter, Depends

from app.ai.gemini_client import AIClient
from app.ai.schemas import MentorTurnRequest
from app.auth import AuthenticatedUser, require_user
from app.errors import AppError
from app.repo.supabase_client import SupabaseClient
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import (
    RateLimiter,
    mentor_turn_with_repair,
    select_mentor_strategy,
    validate_code_limits,
)

router = APIRouter(prefix="/v1")


@router.post("/mentor/turn")
async def mentor_turn(
    body: MentorTurnRequest,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
    ai: AIClient = Depends(get_ai_client),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> dict[str, Any]:
    if body.code:
        validate_code_limits(body.code)
    await limiter.check_async(user.user_id)

    session: dict[str, Any] | None = None
    if body.session_id:
        session = await supabase.get_session(user.user_id, user.token, body.session_id)
        if session is None:
            raise AppError(404, "NOT_FOUND", "Couldn't find that chat. It may have been deleted.")
        history = await supabase.list_messages(user.user_id, user.token, body.session_id)
        stuck_count = int(session.get("stuck_count", 0))
        code_context = body.code or session.get("code_context")
    else:
        history = []
        stuck_count = 0
        code_context = body.code

    strategy = select_mentor_strategy(body.just_explain, stuck_count)
    output, fallback_msg, valid = await asyncio.to_thread(
        mentor_turn_with_repair,
        ai=ai,
        req=body,
        code_context=code_context,
        history=history,
        strategy=strategy,
    )

    if not valid or output is None:
        return {
            "session_id": str(session["id"]) if session is not None else None,
            "move": "question",
            "message": fallback_msg,
            "concepts": [],
            "recommendation": None,
            "fallback": True,
        }

    # Update deterministic stuck counter: reset after direct explanation or progress.
    if strategy == "explain_directly":
        new_stuck = 0
    elif output.learner_stuck:
        new_stuck = stuck_count + 1
    else:
        new_stuck = 0

    created_new_session = False
    if session is None:
        session = await supabase.create_session(
            user_id=user.user_id,
            kind="mentor",
            title=body.message[:60],
            code_context=body.code,
        )
        created_new_session = True

    session_id = str(session["id"])
    try:
        await supabase.update_session_stuck_count(user.user_id, session_id, new_stuck)
        await supabase.add_message(
            user_id=user.user_id,
            session_id=session_id,
            role="user",
            content={"text": body.message},
        )
        assistant_msg = await supabase.add_message(
            user_id=user.user_id,
            session_id=session_id,
            role="assistant",
            content={
                **output.model_dump(),
                "strategy": strategy,
                "prompt_version": "mentor_v1",
            },
        )
    except Exception:
        if created_new_session:
            await supabase.delete_session(user.user_id, session_id)
        raise

    source_id = str(assistant_msg.get("id") or session_id)
    for concept_code in output.concept_codes:
        await supabase.record_evidence(
            user_id=user.user_id,
            concept_code=concept_code,
            kind="dialogue",
            source_id=source_id,
            weight=0.0,
            hint_level=0,
            misconception_code=output.misconception_code,
        )

    return {
        "session_id": session_id,
        "move": output.move,
        "message": output.message,
        "concepts": output.concept_codes,
        "recommendation": None,
        "fallback": False,
    }
