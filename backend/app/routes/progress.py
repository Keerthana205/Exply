import asyncio
import logging
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict

from app.auth import AuthenticatedUser, require_user
from app.config import get_settings
from app.errors import AppError
from app.learner.model import select_recommendations
from app.learner.service import recompute_and_persist_learner_state
from app.repo.supabase_client import SupabaseClient
from app.routes.health import get_supabase_client

router = APIRouter(prefix="/v1")


class DeleteDataRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str


@router.get("/progress")
async def get_progress(
    concept_code: str | None = None,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> dict[str, Any]:
    delay = float(get_settings().reassessment_delay_hours)
    concepts, mis_types, evidence_rows, attempts_res, sessions_res = await asyncio.gather(
        supabase.list_concepts(user.token),
        supabase.list_misconception_types(user.token),
        supabase.list_evidence(user.user_id, user.token),
        supabase.list_attempts(user.user_id, user.token, limit=20),
        supabase.list_sessions(user.user_id, user.token, limit=20),
        return_exceptions=True,
    )
    if isinstance(concepts, BaseException):
        raise concepts
    if isinstance(mis_types, BaseException):
        raise mis_types
    if isinstance(evidence_rows, BaseException):
        raise evidence_rows
    attempts = [] if isinstance(attempts_res, BaseException) else attempts_res
    sessions = [] if isinstance(sessions_res, BaseException) else sessions_res

    mis_desc = {str(m["code"]): str(m["description"]) for m in mis_types}
    mis_concept = {str(m["code"]): str(m["concept_code"]) for m in mis_types}
    evidence_counts = Counter(str(e["concept_code"]) for e in evidence_rows)

    try:
        concept_states, mis_states = await recompute_and_persist_learner_state(
            supabase,
            user.user_id,
            user.token,
            reassessment_hours=delay,
            concepts=concepts,
            evidence_rows=evidence_rows,
            mis_types=mis_types,
        )
    except Exception:
        logging.getLogger("exply").exception("progress_recompute_failed")
        concept_states, mis_states = {}, {}

    recs = select_recommendations(
        concepts=concepts,
        concept_states=concept_states,
        misconceptions=mis_states,
        misconception_concept_map=mis_concept,
        now=datetime.now(UTC),
        reassessment_hours=delay,
        limit=3,
    )

    concept_items: list[dict[str, Any]] = []
    status_counts: Counter[str] = Counter()
    needs_review_count = 0

    for c in concepts:
        code = str(c["code"])
        if concept_code and code != concept_code:
            continue
        st = concept_states.get(code)
        status = st.status if st else "not_seen"
        needs_review = st.needs_review if st else False
        sufficiency = st.sufficiency if st else "low"
        status_counts[status] += 1
        if needs_review:
            needs_review_count += 1
        concept_items.append(
            {
                "code": code,
                "name": str(c["name"]),
                "status": status,
                "needs_review": needs_review,
                "sufficiency": sufficiency,
                "evidence_count": evidence_counts.get(code, 0),
                "demonstrated_at": (
                    st.demonstrated_at.isoformat() if st and st.demonstrated_at else None
                ),
                "last_evidence_at": (
                    st.last_evidence_at.isoformat() if st and st.last_evidence_at else None
                ),
            }
        )

    mis_items = [
        {
            "code": m.code,
            "concept_code": mis_concept.get(m.code, ""),
            "description": mis_desc.get(m.code, m.code),
            "status": m.status,
            "occurrences": m.occurrences,
            "last_seen": m.last_seen.isoformat(),
            "disputed_at": m.disputed_at.isoformat() if m.disputed_at else None,
        }
        for m in sorted(mis_states.values(), key=lambda x: x.last_seen, reverse=True)
    ]

    return {
        "summary": {
            "total_concepts": len(concepts),
            "not_seen": status_counts["not_seen"],
            "exposed": status_counts["exposed"],
            "practising": status_counts["practising"],
            "demonstrated": status_counts["demonstrated"],
            "retained": status_counts["retained"],
            "needs_review": needs_review_count,
            "total_attempts": len(attempts),
            "total_sessions": len(sessions),
        },
        "concepts": concept_items,
        "misconceptions": mis_items,
        "recommendations": [
            {
                "concept_code": r.concept_code,
                "reason": r.reason,
                "priority_group": r.priority_group,
                "misconception_code": r.misconception_code,
            }
            for r in recs
        ],
        "history": attempts,
        "sessions": sessions,
        "next_cursor": None,
    }


@router.get("/sessions/{session_id}")
async def get_session_detail(
    session_id: str,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> dict[str, Any]:
    session = await supabase.get_session(user.user_id, user.token, session_id)
    if session is None:
        raise AppError(404, "NOT_FOUND", "Couldn't find that chat. It may have been deleted.")
    messages = await supabase.list_messages(
        user.user_id, user.token, session_id, limit=50
    )
    return {
        "session": session,
        "messages": messages,
    }


@router.delete("/profile/data", status_code=204)
async def delete_my_data(
    body: DeleteDataRequest,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> Response:
    if body.confirm != "DELETE":
        raise AppError(
            400,
            "BAD_REQUEST",
            'Type "DELETE" to confirm erasing your learning data.',
        )
    await supabase.delete_user_learning_data(user.user_id)
    return Response(status_code=204)


@router.delete("/profile/account", status_code=204)
async def delete_my_account(
    body: DeleteDataRequest,
    user: AuthenticatedUser = Depends(require_user),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> Response:
    if body.confirm != "DELETE":
        raise AppError(
            400,
            "BAD_REQUEST",
            'Type "DELETE" to confirm permanently deleting your account.',
        )
    await supabase.delete_user_account(user.user_id)
    return Response(status_code=204)
