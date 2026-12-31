from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends

from app.auth import AuthenticatedUser, require_user
from app.errors import AppError
from app.learner.service import get_recommendations_for_user
from app.repo.supabase_client import SupabaseClient
from app.routes.health import get_supabase_client

router = APIRouter(prefix="/v1")


@router.get("/recommendations")
async def list_recommendations(
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> dict[str, Any]:
    recs = await get_recommendations_for_user(supabase, user.user_id, user.token, limit=3)
    return {
        "recommendations": [
            {
                "concept_code": r.concept_code,
                "reason": r.reason,
                "priority_group": r.priority_group,
                "misconception_code": r.misconception_code,
            }
            for r in recs
        ]
    }


@router.post("/misconceptions/{code}/dispute")
async def dispute_misconception(
    code: str,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> dict[str, Any]:
    updated = await supabase.dispute_misconception(
        user_id=user.user_id,
        code=code,
        disputed_at_iso=datetime.now(UTC).isoformat(),
    )
    if updated is None:
        raise AppError(
            404, "NOT_FOUND", "Couldn't find that item to update. Refresh Progress and try again."
        )
    return {"misconception": updated}
