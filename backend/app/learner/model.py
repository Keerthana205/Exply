"""Pure deterministic learner knowledge modelling and recommendation rules (PRD Sections 16-17).

This module has no I/O or database dependencies so every rule is 100% unit-testable
with explicit clocks and event fixtures.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

RULE_VERSION = 1
DETERMINISTIC_TYPES = frozenset({"predict_output", "mcq", "find_bug", "fill_blank"})


@dataclass(frozen=True)
class EvidenceEvent:
    concept_code: str
    kind: str  # "exposure" | "dialogue" | "attempt" | "hint"
    source_id: str
    occurred_at: datetime
    success: bool | None = None
    weight: float = 0.0
    hint_level: int = 0
    misconception_code: str | None = None
    exercise_id: str | None = None
    exercise_type: str | None = None
    exercise_source: str | None = None  # "seed" | "generated"
    evaluator: str | None = None  # "exact" | "mcq" | "line_match" | "ast" | "ai_rubric" | ...
    trust: str = "high"  # "high" | "ai"


@dataclass(frozen=True)
class ConceptState:
    concept_code: str
    status: str  # not_seen | exposed | practising | demonstrated | retained
    needs_review: bool
    sufficiency: str  # low | medium | high
    demonstrated_at: datetime | None
    last_evidence_at: datetime | None
    rule_version: int = RULE_VERSION


@dataclass(frozen=True)
class MisconceptionState:
    code: str
    status: str  # suspected | recurring | improving | resolved | disputed
    occurrences: int
    first_seen: datetime
    last_seen: datetime
    disputed_at: datetime | None = None


@dataclass(frozen=True)
class Recommendation:
    concept_code: str
    reason: str
    priority_group: str
    misconception_code: str | None = None


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _hint_weight(hint_level: int) -> float:
    if hint_level <= 0:
        return 1.0
    if hint_level <= 2:
        return 0.5
    if hint_level == 3:
        return 0.25
    return 0.0


def effective_attempt_weight(event: EvidenceEvent) -> float:
    """Compute effective weight per PRD Section 16 multipliers."""
    base = _hint_weight(event.hint_level)
    if base <= 0.0:
        return 0.0
    weight = base
    if event.exercise_source == "generated":
        weight *= 0.7
    if event.evaluator == "ai_rubric":
        weight *= 0.5
    elif event.evaluator == "self_reported":
        weight *= 0.6
    # If caller explicitly passed a smaller positive weight (e.g. from DB row), respect it.
    if event.weight > 0 and event.weight < weight:
        weight = float(event.weight)
    return round(weight, 4)


def compute_concept_state(
    events: list[EvidenceEvent],
    concept_code: str,
    reassessment_hours: float = 72.0,
) -> ConceptState:
    relevant = sorted(
        (e for e in events if e.concept_code == concept_code),
        key=lambda e: _ensure_utc(e.occurred_at),
    )
    if not relevant:
        return ConceptState(
            concept_code=concept_code,
            status="not_seen",
            needs_review=False,
            sufficiency="low",
            demonstrated_at=None,
            last_evidence_at=None,
        )

    last_evidence_at = _ensure_utc(relevant[-1].occurred_at)
    has_exposure = any(e.kind in ("exposure", "hint") for e in relevant)
    has_dialogue = any(e.kind == "dialogue" for e in relevant)

    solved_exercise_ids: set[str] = set()
    scored_attempts: list[tuple[EvidenceEvent, float]] = []
    unhinted_correct_events: list[EvidenceEvent] = []
    unhinted_correct_types: set[str] = set()
    unhinted_correct_items: set[str] = set()
    has_seed_deterministic_correct = False

    status = "exposed" if has_exposure else "not_seen"
    if has_dialogue:
        status = "practising"

    demonstrated_at: datetime | None = None
    delay = timedelta(hours=reassessment_hours)

    for ev in relevant:
        if ev.kind != "attempt" or ev.success is None:
            continue

        item_key = ev.exercise_id or ev.source_id
        ev_time = _ensure_utc(ev.occurred_at)

        # Repeat of an already-solved exercise adds no positive evidence.
        if ev.success and item_key in solved_exercise_ids:
            continue

        if ev.success:
            credit = effective_attempt_weight(ev)
            scored_attempts.append((ev, credit))
            if credit > 0:
                solved_exercise_ids.add(item_key)
                if ev.hint_level == 0:
                    unhinted_correct_events.append(ev)
                    unhinted_correct_items.add(item_key)
                    if ev.exercise_type:
                        unhinted_correct_types.add(ev.exercise_type)
                    is_det = (
                        ev.exercise_type in DETERMINISTIC_TYPES
                        or ev.evaluator in ("exact", "mcq", "line_match", "ast")
                    )
                    if is_det and ev.exercise_source == "seed":
                        has_seed_deterministic_correct = True
        else:
            # Failed attempt always counts in full with 0 credit.
            scored_attempts.append((ev, 0.0))

        if status in ("not_seen", "exposed"):
            status = "practising"

        last5 = scored_attempts[-5:]
        avg_credit = (sum(c for _, c in last5) / len(last5)) if last5 else 0.0

        # Demonstrated entry check.
        if demonstrated_at is None:
            if (
                len(unhinted_correct_items) >= 2
                and len(unhinted_correct_types) >= 2
                and has_seed_deterministic_correct
                and avg_credit >= 0.7
            ):
                status = "demonstrated"
                demonstrated_at = ev_time
        else:
            # Retained entry check: unhinted correct deterministic answer on an unseen item >= 72h.
            is_det = (
                ev.exercise_type in DETERMINISTIC_TYPES
                or ev.evaluator in ("exact", "mcq", "line_match", "ast")
            )
            if (
                ev.success
                and ev.hint_level == 0
                and is_det
                and ev_time - demonstrated_at >= delay
            ):
                status = "retained"

    # Needs review flag: set when >= 2 of last 5 scored attempts fail,
    # cleared by 2 consecutive unhinted successes at the tail.
    last5_events = scored_attempts[-5:]
    failures_in_last5 = sum(1 for e, _ in last5_events if e.success is False)
    last2_events = scored_attempts[-2:]
    cleared_by_two_unhinted = (
        len(last2_events) == 2
        and all(e.success is True and e.hint_level == 0 for e, _ in last2_events)
    )
    needs_review = failures_in_last5 >= 2 and not cleared_by_two_unhinted

    if needs_review and status == "retained":
        status = "demonstrated"

    # Evidence sufficiency.
    scored_count = len(scored_attempts)
    scored_types = {e.exercise_type for e, _ in scored_attempts if e.exercise_type}
    if scored_count >= 4 and len(scored_types) >= 2:
        sufficiency = "high"
    elif scored_count >= 2:
        sufficiency = "medium"
    else:
        sufficiency = "low"

    return ConceptState(
        concept_code=concept_code,
        status=status,
        needs_review=needs_review,
        sufficiency=sufficiency,
        demonstrated_at=demonstrated_at,
        last_evidence_at=last_evidence_at,
    )


def compute_misconceptions(
    events: list[EvidenceEvent],
    reassessment_hours: float = 72.0,
    disputed_map: dict[str, datetime] | None = None,
) -> dict[str, MisconceptionState]:
    disputes = disputed_map or {}
    delay = timedelta(hours=reassessment_hours)
    ordered = sorted(events, key=lambda e: _ensure_utc(e.occurred_at))

    # Track per-code observations & recovery successes.
    by_code_obs: dict[str, list[EvidenceEvent]] = {}
    by_code_recoveries: dict[str, list[EvidenceEvent]] = {}

    for ev in ordered:
        code = ev.misconception_code
        if not code:
            continue
        if ev.success is False or ev.kind in ("dialogue", "exposure"):
            by_code_obs.setdefault(code, []).append(ev)
        elif ev.kind == "attempt" and ev.success is True and ev.hint_level == 0:
            by_code_recoveries.setdefault(code, []).append(ev)

    results: dict[str, MisconceptionState] = {}
    all_codes = set(by_code_obs.keys()) | set(disputes.keys())

    for code in sorted(all_codes):
        obs = by_code_obs.get(code, [])
        if not obs and code in disputes:
            ts = _ensure_utc(disputes[code])
            results[code] = MisconceptionState(
                code=code,
                status="disputed",
                occurrences=0,
                first_seen=ts,
                last_seen=ts,
                disputed_at=ts,
            )
            continue

        first_seen = _ensure_utc(obs[0].occurred_at)
        last_seen = _ensure_utc(obs[-1].occurred_at)

        # Deduplicate retries of the exact same item/session (T-16).
        distinct_keys: dict[str, EvidenceEvent] = {}
        for o in obs:
            key = o.exercise_id or o.source_id
            if key not in distinct_keys:
                distinct_keys[key] = o
        distinct_obs = list(distinct_keys.values())
        occurrences = len(distinct_obs)

        disputed_at = _ensure_utc(disputes[code]) if code in disputes else None
        if disputed_at is not None:
            new_after_dispute = [
                o for o in distinct_obs if _ensure_utc(o.occurred_at) > disputed_at
            ]
            if not new_after_dispute:
                results[code] = MisconceptionState(
                    code=code,
                    status="disputed",
                    occurrences=occurrences,
                    first_seen=first_seen,
                    last_seen=last_seen,
                    disputed_at=disputed_at,
                )
                continue

        all_ai = all(o.trust == "ai" for o in distinct_obs)
        needed_for_recurring = 3 if all_ai else 2
        if occurrences >= needed_for_recurring:
            status = "recurring"
        else:
            status = "suspected"

        # Recovery check: unhinted successes on targeted items after last observation.
        recoveries = [
            r
            for r in by_code_recoveries.get(code, [])
            if _ensure_utc(r.occurred_at) > last_seen
        ]
        if len(recoveries) >= 2 and (
            _ensure_utc(recoveries[-1].occurred_at)
            - _ensure_utc(recoveries[0].occurred_at)
            >= delay
        ):
            status = "resolved"
        elif len(recoveries) >= 1:
            status = "improving"

        results[code] = MisconceptionState(
            code=code,
            status=status,
            occurrences=occurrences,
            first_seen=first_seen,
            last_seen=last_seen,
            disputed_at=disputed_at,
        )

    return results


def select_recommendations(
    concepts: list[dict[str, Any]],
    concept_states: dict[str, ConceptState],
    misconceptions: dict[str, MisconceptionState],
    misconception_concept_map: dict[str, str],
    now: datetime,
    reassessment_hours: float = 72.0,
    limit: int = 3,
) -> list[Recommendation]:
    now_utc = _ensure_utc(now)
    delay = timedelta(hours=reassessment_hours)
    recs: list[Recommendation] = []
    seen_concepts: set[str] = set()

    def _add(concept: str, reason: str, group: str, mis: str | None = None) -> None:
        if len(recs) >= limit or concept in seen_concepts:
            return
        seen_concepts.add(concept)
        recs.append(
            Recommendation(
                concept_code=concept,
                reason=reason,
                priority_group=group,
                misconception_code=mis,
            )
        )

    # 1. Recurring misconception (ignoring disputed).
    for mis in sorted(misconceptions.values(), key=lambda m: m.last_seen, reverse=True):
        if mis.status == "recurring":
            concept = misconception_concept_map.get(mis.code)
            if concept:
                _add(
                    concept,
                    f"Recurring mistake detected in {concept.replace('_', ' ')}.",
                    "recurring_misconception",
                    mis.code,
                )

    # 2. Needs review.
    for code, st in concept_states.items():
        if st.needs_review:
            _add(
                code,
                f"Recent errors show {code.replace('_', ' ')} needs review.",
                "needs_review",
            )

    # 3. Due reassessment (Demonstrated >= reassessment_hours ago).
    for code, st in concept_states.items():
        if (
            st.status == "demonstrated"
            and st.demonstrated_at is not None
            and now_utc - _ensure_utc(st.demonstrated_at) >= delay
        ):
            _add(
                code,
                f"Ready for a quick reassessment on {code.replace('_', ' ')}.",
                "due_reassessment",
            )

    # 4. Practising.
    for code, st in concept_states.items():
        if st.status == "practising":
            _add(
                code,
                f"Continue practising {code.replace('_', ' ')}.",
                "practising",
            )

    # 5. Next unseen concept whose prerequisites are met.
    sorted_concepts = sorted(concepts, key=lambda c: int(c.get("sort_order", 0)))
    for c in sorted_concepts:
        code = str(c["code"])
        st = concept_states.get(code)
        if st is not None and st.status != "not_seen":
            continue
        prereqs = c.get("prerequisites") or []
        if all(
            (concept_states.get(p) is not None and concept_states[p].status in (
                "practising",
                "demonstrated",
                "retained",
            ))
            for p in prereqs
        ):
            _add(
                code,
                f"Next recommended topic: {str(c.get('name', code))}.",
                "next_unseen",
            )

    return recs


def build_learner_context(
    concept_codes: list[str],
    concept_states: dict[str, ConceptState],
    misconceptions: dict[str, MisconceptionState],
    misconception_descriptions: dict[str, str] | None = None,
) -> str:
    """Format concise learner history for injection into Explain/Mentor/Debug/Hint prompts.

    Disputed misconceptions are strictly excluded (T-17). At most 2 active misconceptions included.
    """
    descs = misconception_descriptions or {}
    lines: list[str] = []

    if concept_codes:
        state_bits = []
        for code in concept_codes[:3]:
            st = concept_states.get(code)
            label = st.status if st else "not_seen"
            state_bits.append(f"{code}: {label}")
        lines.append("Learner concept states: " + ", ".join(state_bits))

    active_mis = [
        m
        for m in misconceptions.values()
        if m.status in ("recurring", "suspected", "improving")
    ]
    active_mis.sort(
        key=lambda m: (0 if m.status == "recurring" else 1, -m.occurrences)
    )
    top_mis = active_mis[:2]
    if top_mis:
        lines.append("Active misconceptions (address gently, use a fresh angle):")
        for m in top_mis:
            desc = descs.get(m.code, m.code)
            lines.append(f"- {m.code} ({m.status}): {desc}")

    return "\n".join(lines)
