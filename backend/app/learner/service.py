import logging
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.learner.model import (
    ConceptState,
    EvidenceEvent,
    MisconceptionState,
    Recommendation,
    build_learner_context,
    compute_concept_state,
    compute_misconceptions,
    select_recommendations,
)
from app.repo.supabase_client import SupabaseClient

logger = logging.getLogger("exply")


def _parse_ts(value: str | None) -> datetime:
    if not value:
        return datetime.now(UTC)
    text = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return datetime.now(UTC)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _rows_to_events(rows: list[dict[str, Any]]) -> list[EvidenceEvent]:
    events: list[EvidenceEvent] = []
    for row in rows:
        events.append(
            EvidenceEvent(
                concept_code=str(row["concept_code"]),
                kind=str(row["kind"]),
                source_id=str(row["source_id"]),
                occurred_at=_parse_ts(row.get("occurred_at")),
                success=row.get("success"),
                weight=float(row.get("weight") or 0.0),
                hint_level=int(row.get("hint_level") or 0),
                misconception_code=row.get("misconception_code"),
                exercise_id=row.get("exercise_id"),
                trust="ai" if row.get("kind") in ("dialogue", "exposure") else "high",
            )
        )
    return events


async def recompute_and_persist_learner_state(
    supabase: SupabaseClient,
    user_id: str,
    user_token: str,
    reassessment_hours: float | None = None,
    concepts: list[dict[str, Any]] | None = None,
    evidence_rows: list[dict[str, Any]] | None = None,
    mis_types: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, ConceptState], dict[str, MisconceptionState]]:
    delay = (
        float(reassessment_hours)
        if reassessment_hours is not None
        else float(get_settings().reassessment_delay_hours)
    )
    if concepts is None:
        concepts = await supabase.list_concepts(user_token)
    if evidence_rows is None:
        evidence_rows = await supabase.list_evidence(user_id, user_token)
    if mis_types is None:
        mis_types = await supabase.list_misconception_types(user_token)
    existing_mis = await supabase.list_learner_misconceptions(user_id, user_token)

    disputed_map = {
        str(m["code"]): _parse_ts(m.get("disputed_at"))
        for m in existing_mis
        if m.get("disputed_at")
    }

    events = _rows_to_events(evidence_rows)
    concept_states: dict[str, ConceptState] = {}
    state_rows: list[dict[str, Any]] = []
    for c in concepts:
        code = str(c["code"])
        st = compute_concept_state(events, code, reassessment_hours=delay)
        concept_states[code] = st
        state_rows.append(
            {
                "user_id": user_id,
                "concept_code": st.concept_code,
                "status": st.status,
                "needs_review": st.needs_review,
                "sufficiency": st.sufficiency,
                "demonstrated_at": (
                    st.demonstrated_at.isoformat() if st.demonstrated_at else None
                ),
                "last_evidence_at": (
                    st.last_evidence_at.isoformat() if st.last_evidence_at else None
                ),
                "rule_version": st.rule_version,
            }
        )

    mis_states = compute_misconceptions(
        events,
        reassessment_hours=delay,
        disputed_map=disputed_map,
    )
    valid_mis_codes = {str(m["code"]) for m in mis_types}
    mis_states = {
        code: state for code, state in mis_states.items() if code in valid_mis_codes
    }
    mis_rows = [
        {
            "user_id": user_id,
            "code": m.code,
            "status": m.status,
            "occurrences": m.occurrences,
            "first_seen": m.first_seen.isoformat(),
            "last_seen": m.last_seen.isoformat(),
            "disputed_at": m.disputed_at.isoformat() if m.disputed_at else None,
        }
        for m in mis_states.values()
    ]

    await supabase.upsert_concept_states(state_rows)
    await supabase.upsert_learner_misconceptions(mis_rows)
    return concept_states, mis_states


async def get_recommendations_for_user(
    supabase: SupabaseClient,
    user_id: str,
    user_token: str,
    limit: int = 3,
) -> list[Recommendation]:
    delay = float(get_settings().reassessment_delay_hours)
    concepts = await supabase.list_concepts(user_token)
    mis_types = await supabase.list_misconception_types(user_token)
    mis_concept_map = {str(m["code"]): str(m["concept_code"]) for m in mis_types}

    concept_states, mis_states = await recompute_and_persist_learner_state(
        supabase, user_id, user_token, reassessment_hours=delay
    )
    return select_recommendations(
        concepts=concepts,
        concept_states=concept_states,
        misconceptions=mis_states,
        misconception_concept_map=mis_concept_map,
        now=datetime.now(UTC),
        reassessment_hours=delay,
        limit=limit,
    )


async def get_prompt_learner_context(
    supabase: SupabaseClient,
    user_id: str,
    user_token: str,
    concept_codes: list[str] | None = None,
) -> str:
    """Safely load learner context for prompt injection; returns empty string if unavailable."""
    try:
        delay = float(get_settings().reassessment_delay_hours)
        evidence_rows = await supabase.list_evidence(user_id, user_token)
        existing_mis = await supabase.list_learner_misconceptions(user_id, user_token)
        mis_types = await supabase.list_misconception_types(user_token)
        descs = {str(m["code"]): str(m["description"]) for m in mis_types}
        disputed_map = {
            str(m["code"]): _parse_ts(m.get("disputed_at"))
            for m in existing_mis
            if m.get("disputed_at")
        }
        events = _rows_to_events(evidence_rows)
        target_concepts = concept_codes or sorted({e.concept_code for e in events})
        states = {
            code: compute_concept_state(events, code, reassessment_hours=delay)
            for code in target_concepts
        }
        mis_states = compute_misconceptions(
            events, reassessment_hours=delay, disputed_map=disputed_map
        )
        return build_learner_context(target_concepts, states, mis_states, descs)
    except Exception as exc:
        logger.warning("learner_context_unavailable error=%s", type(exc).__name__)
        return ""
