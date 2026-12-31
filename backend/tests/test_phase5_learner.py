"""Phase 5 learner intelligence tests covering T-11 through T-18 (PRD Section 21)."""

from datetime import UTC, datetime, timedelta

from app.learner.model import (
    EvidenceEvent,
    build_learner_context,
    compute_concept_state,
    compute_misconceptions,
    select_recommendations,
)

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

CONCEPTS = [
    {
        "code": "variables_and_types",
        "name": "Variables and types",
        "sort_order": 1,
        "prerequisites": [],
    },
    {"code": "loops", "name": "Loops", "sort_order": 2, "prerequisites": ["variables_and_types"]},
    {"code": "recursion", "name": "Recursion", "sort_order": 3, "prerequisites": []},
]
MIS_CONCEPT_MAP = {
    "REC_NO_BASE": "recursion",
    "LOOP_OFF_BY_ONE": "loops",
}


def test_t11_ten_explanations_stay_exposed() -> None:
    events = [
        EvidenceEvent(
            concept_code="loops",
            kind="exposure",
            source_id=f"exp-{i}",
            occurred_at=T0 + timedelta(minutes=i),
        )
        for i in range(10)
    ]
    st = compute_concept_state(events, "loops")
    assert st.status == "exposed"
    assert st.sufficiency == "low"
    assert st.demonstrated_at is None


def test_t12_single_unhinted_correct_is_practising() -> None:
    events = [
        EvidenceEvent(
            concept_code="loops",
            kind="attempt",
            source_id="a1",
            exercise_id="ex-1",
            exercise_type="predict_output",
            exercise_source="seed",
            evaluator="exact",
            success=True,
            hint_level=0,
            occurred_at=T0,
        )
    ]
    st = compute_concept_state(events, "loops")
    assert st.status == "practising"
    assert st.sufficiency == "low"


def test_t13_two_types_correct_with_seed_is_demonstrated() -> None:
    events = [
        EvidenceEvent(
            concept_code="loops",
            kind="attempt",
            source_id="a1",
            exercise_id="ex-1",
            exercise_type="predict_output",
            exercise_source="seed",
            evaluator="exact",
            success=True,
            hint_level=0,
            occurred_at=T0,
        ),
        EvidenceEvent(
            concept_code="loops",
            kind="attempt",
            source_id="a2",
            exercise_id="ex-2",
            exercise_type="mcq",
            exercise_source="seed",
            evaluator="mcq",
            success=True,
            hint_level=0,
            occurred_at=T0 + timedelta(minutes=10),
        ),
    ]
    st = compute_concept_state(events, "loops")
    assert st.status == "demonstrated"
    assert st.demonstrated_at == T0 + timedelta(minutes=10)
    assert st.sufficiency == "medium"


def test_t14_delayed_unseen_deterministic_correct_is_retained() -> None:
    events = [
        EvidenceEvent(
            concept_code="loops",
            kind="attempt",
            source_id="a1",
            exercise_id="ex-1",
            exercise_type="predict_output",
            exercise_source="seed",
            evaluator="exact",
            success=True,
            hint_level=0,
            occurred_at=T0,
        ),
        EvidenceEvent(
            concept_code="loops",
            kind="attempt",
            source_id="a2",
            exercise_id="ex-2",
            exercise_type="mcq",
            exercise_source="seed",
            evaluator="mcq",
            success=True,
            hint_level=0,
            occurred_at=T0 + timedelta(minutes=5),
        ),
        EvidenceEvent(
            concept_code="loops",
            kind="attempt",
            source_id="a3",
            exercise_id="ex-3",
            exercise_type="fill_blank",
            exercise_source="seed",
            evaluator="ast",
            success=True,
            hint_level=0,
            occurred_at=T0 + timedelta(hours=73),
        ),
    ]
    st = compute_concept_state(events, "loops", reassessment_hours=72.0)
    assert st.status == "retained"


def test_t15_recurring_misconception_changes_context_and_recommendations() -> None:
    events = [
        EvidenceEvent(
            concept_code="recursion",
            kind="attempt",
            source_id="a1",
            exercise_id="rec-1",
            success=False,
            misconception_code="REC_NO_BASE",
            trust="high",
            occurred_at=T0,
        ),
        EvidenceEvent(
            concept_code="recursion",
            kind="attempt",
            source_id="a2",
            exercise_id="rec-2",
            success=False,
            misconception_code="REC_NO_BASE",
            trust="high",
            occurred_at=T0 + timedelta(minutes=5),
        ),
    ]
    mis = compute_misconceptions(events)
    assert mis["REC_NO_BASE"].status == "recurring"
    assert mis["REC_NO_BASE"].occurrences == 2

    states = {c["code"]: compute_concept_state(events, c["code"]) for c in CONCEPTS}
    recs = select_recommendations(
        concepts=CONCEPTS,
        concept_states=states,
        misconceptions=mis,
        misconception_concept_map=MIS_CONCEPT_MAP,
        now=T0 + timedelta(hours=1),
    )
    assert recs[0].concept_code == "recursion"
    assert recs[0].priority_group == "recurring_misconception"
    assert recs[0].misconception_code == "REC_NO_BASE"

    ctx = build_learner_context(
        ["recursion"],
        states,
        mis,
        {"REC_NO_BASE": "Recursion without a reachable base case."},
    )
    assert "REC_NO_BASE" in ctx
    assert "recurring" in ctx


def test_t16_same_item_failed_twice_stays_suspected() -> None:
    events = [
        EvidenceEvent(
            concept_code="recursion",
            kind="attempt",
            source_id="a1",
            exercise_id="rec-same",
            success=False,
            misconception_code="REC_NO_BASE",
            trust="high",
            occurred_at=T0,
        ),
        EvidenceEvent(
            concept_code="recursion",
            kind="attempt",
            source_id="a2",
            exercise_id="rec-same",
            success=False,
            misconception_code="REC_NO_BASE",
            trust="high",
            occurred_at=T0 + timedelta(minutes=5),
        ),
    ]
    mis = compute_misconceptions(events)
    assert mis["REC_NO_BASE"].status == "suspected"
    assert mis["REC_NO_BASE"].occurrences == 1


def test_t17_disputed_misconception_removed_from_prompt_and_recs() -> None:
    events = [
        EvidenceEvent(
            concept_code="recursion",
            kind="attempt",
            source_id="a1",
            exercise_id="rec-1",
            success=False,
            misconception_code="REC_NO_BASE",
            trust="high",
            occurred_at=T0,
        ),
        EvidenceEvent(
            concept_code="recursion",
            kind="attempt",
            source_id="a2",
            exercise_id="rec-2",
            success=False,
            misconception_code="REC_NO_BASE",
            trust="high",
            occurred_at=T0 + timedelta(minutes=5),
        ),
    ]
    disputed_at = T0 + timedelta(minutes=10)
    mis = compute_misconceptions(events, disputed_map={"REC_NO_BASE": disputed_at})
    assert mis["REC_NO_BASE"].status == "disputed"

    states = {c["code"]: compute_concept_state(events, c["code"]) for c in CONCEPTS}
    recs = select_recommendations(
        concepts=CONCEPTS,
        concept_states=states,
        misconceptions=mis,
        misconception_concept_map=MIS_CONCEPT_MAP,
        now=T0 + timedelta(hours=1),
    )
    assert all(r.misconception_code != "REC_NO_BASE" for r in recs)

    ctx = build_learner_context(["recursion"], states, mis)
    assert "REC_NO_BASE" not in ctx


def test_t18_recompute_is_deterministic() -> None:
    events = [
        EvidenceEvent(
            concept_code="variables_and_types",
            kind="exposure",
            source_id="e1",
            occurred_at=T0,
        ),
        EvidenceEvent(
            concept_code="variables_and_types",
            kind="attempt",
            source_id="a1",
            exercise_id="v1",
            exercise_type="predict_output",
            exercise_source="seed",
            evaluator="exact",
            success=True,
            hint_level=0,
            occurred_at=T0 + timedelta(minutes=2),
        ),
        EvidenceEvent(
            concept_code="variables_and_types",
            kind="attempt",
            source_id="a2",
            exercise_id="v2",
            exercise_type="mcq",
            exercise_source="seed",
            evaluator="mcq",
            success=True,
            hint_level=0,
            occurred_at=T0 + timedelta(minutes=4),
        ),
    ]
    s1 = compute_concept_state(events, "variables_and_types")
    s2 = compute_concept_state(list(reversed(events)), "variables_and_types")
    assert s1 == s2
