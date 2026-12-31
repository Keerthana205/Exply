import asyncio
from typing import Any

from fastapi import APIRouter, Depends

from app.auth import AuthenticatedUser, require_user
from app.repo.supabase_client import SupabaseClient
from app.routes.explain import get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import RateLimiter

router = APIRouter(prefix="/v1")


@router.get("/profile")
async def get_profile(
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> dict[str, Any]:
    async def _safe_states() -> list[dict[str, Any]]:
        try:
            return await supabase.list_concept_states(user.user_id, user.token)
        except Exception:
            return []

    async def _safe_misconceptions() -> list[dict[str, Any]]:
        try:
            return await supabase.list_learner_misconceptions(user.user_id, user.token)
        except Exception:
            return []

    profile, concepts, states_res, misconceptions = await asyncio.gather(
        supabase.get_profile(user.user_id, user.token),
        supabase.list_concepts(user.token),
        _safe_states(),
        _safe_misconceptions(),
    )
    if profile is None:
        profile = await supabase.upsert_profile(user.user_id, self_level="beginner")
    stored_states = {str(s["concept_code"]): s for s in states_res}

    return {
        "self_level": profile.get("self_level", "beginner"),
        "concepts": [
            {
                "code": c["code"],
                "name": c["name"],
                "status": stored_states.get(str(c["code"]), {}).get("status", "not_seen"),
                "needs_review": bool(
                    stored_states.get(str(c["code"]), {}).get("needs_review", False)
                ),
                "sufficiency": stored_states.get(str(c["code"]), {}).get(
                    "sufficiency", "low"
                ),
                "demonstrated_at": stored_states.get(str(c["code"]), {}).get(
                    "demonstrated_at"
                ),
                "last_evidence_at": stored_states.get(str(c["code"]), {}).get(
                    "last_evidence_at"
                ),
            }
            for c in concepts
        ],
        "misconceptions": misconceptions,
    }


@router.get("/usage")
async def get_ai_usage(
    user: AuthenticatedUser = Depends(require_user),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> dict[str, Any]:
    usage = await limiter.get_usage_async(user.user_id)
    return {
        "user_id": user.user_id,
        **usage,
    }
