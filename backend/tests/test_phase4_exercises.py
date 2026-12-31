import json
from typing import Any

from fastapi.testclient import TestClient

from app.auth import AuthenticatedUser, require_user
from app.errors import AppError
from app.evaluate.evaluator import evaluate_attempt
from app.main import create_app
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import UserRateLimiter


class FakeAI:
    def __init__(self, response: str, error: Exception | None = None) -> None:
        self._response = response
        self._error = error

    def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
        if self._error is not None:
            raise self._error
        return self._response


class FakeSupabase:
    def __init__(self) -> None:
        self.exercises: list[dict[str, Any]] = [
            {
                "id": "10000000-0000-4000-8000-000000000101",
                "owner_id": None,
                "concept_code": "variables_and_types",
                "type": "predict_output",
                "difficulty": 1,
                "prompt": {"question": "What does this print?", "code": "print(5)"},
                "source": "seed",
            }
        ]
        self.keys: dict[str, dict[str, Any]] = {
            "10000000-0000-4000-8000-000000000101": {
                "expected_output": "5",
                "explanation": "Prints 5.",
                "misconception_code": "VAR_REASSIGN_ORDER",
            }
        }
        self.attempts: list[dict[str, Any]] = []
        self.evidence: list[dict[str, Any]] = []
        self.hints: list[dict[str, Any]] = []

    async def list_exercises(
        self,
        user_token: str,
        concept_code: str | None = None,
        exercise_type: str | None = None,
        difficulty: int | None = None,
        source: str | None = None,
    ) -> list[dict[str, Any]]:
        out = self.exercises
        if concept_code:
            out = [e for e in out if e["concept_code"] == concept_code]
        if exercise_type:
            out = [e for e in out if e["type"] == exercise_type]
        if difficulty is not None:
            out = [e for e in out if e["difficulty"] == difficulty]
        if source:
            out = [e for e in out if e["source"] == source]
        return list(out)

    async def get_exercise(self, user_token: str, exercise_id: str) -> dict[str, Any] | None:
        return next((e for e in self.exercises if e["id"] == exercise_id), None)

    async def get_exercise_key(self, exercise_id: str) -> dict[str, Any] | None:
        return self.keys.get(exercise_id)

    async def create_exercise_with_key(
        self,
        owner_id: str,
        concept_code: str,
        exercise_type: str,
        difficulty: int,
        prompt: dict[str, Any],
        answer_key: dict[str, Any],
        source: str = "generated",
    ) -> dict[str, Any]:
        ex = {
            "id": f"gen-{len(self.exercises) + 1}",
            "owner_id": owner_id,
            "concept_code": concept_code,
            "type": exercise_type,
            "difficulty": difficulty,
            "prompt": prompt,
            "source": source,
        }
        self.exercises.append(ex)
        self.keys[ex["id"]] = answer_key
        return ex

    async def get_attempt_by_idempotency_key(
        self,
        user_id: str,
        user_token: str,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        return next(
            (a for a in self.attempts if a["idempotency_key"] == idempotency_key),
            None,
        )

    async def list_hints(
        self,
        user_id: str,
        user_token: str,
        session_id: str | None = None,
        exercise_id: str | None = None,
    ) -> list[dict[str, Any]]:
        return [h for h in self.hints if h.get("exercise_id") == exercise_id]

    async def save_attempt(
        self,
        user_id: str,
        exercise_id: str,
        idempotency_key: str,
        answer: str,
        correct: bool,
        score: float,
        evaluator: str,
        max_hint_level: int,
        feedback: dict[str, Any],
    ) -> dict[str, Any]:
        row = {
            "id": f"att-{len(self.attempts) + 1}",
            "exercise_id": exercise_id,
            "idempotency_key": idempotency_key,
            "answer": answer,
            "correct": correct,
            "score": score,
            "evaluator": evaluator,
            "max_hint_level": max_hint_level,
            "feedback": feedback,
        }
        self.attempts.append(row)
        return row

    async def record_evidence(self, **kwargs: Any) -> None:
        self.evidence.append(kwargs)


def _make_client(fake_db: FakeSupabase, fake_ai: FakeAI) -> TestClient:
    app = create_app()
    app.dependency_overrides[require_user] = lambda: AuthenticatedUser(
        user_id="user-1", token="tok"
    )
    app.dependency_overrides[get_supabase_client] = lambda: fake_db
    app.dependency_overrides[get_ai_client] = lambda: fake_ai
    app.dependency_overrides[get_rate_limiter] = lambda: UserRateLimiter(max_calls=20)
    return TestClient(app)


def test_evaluators_all_six_types() -> None:
    # 1. predict_output
    res = evaluate_attempt(
        "predict_output",
        "5\r\n",
        {},
        {"expected_output": "5", "misconception_code": "VAR_REASSIGN_ORDER"},
    )
    assert res.correct is True
    assert res.evaluator == "exact"
    assert res.evidence_weight == 1.0

    # 2. mcq with misconception mapping
    res_mcq = evaluate_attempt(
        "mcq",
        "a",
        {},
        {
            "correct_option": "b",
            "wrong_misconceptions": {"a": "VAR_STR_INT_CONFUSION"},
        },
    )
    assert res_mcq.correct is False
    assert res_mcq.misconception_code == "VAR_STR_INT_CONFUSION"

    # 3. find_bug
    res_bug = evaluate_attempt(
        "find_bug",
        "2",
        {},
        {"correct_option": "2", "wrong_misconceptions": {"1": "COND_ASSIGN_COMPARE"}},
    )
    assert res_bug.correct is True
    assert res_bug.evaluator == "line_match"

    # 4. fill_blank AST equivalence (extra whitespace ignored)
    res_fill = evaluate_attempt(
        "fill_blank",
        "int(  s  )",
        {},
        {"accepted_ast": ["int(s)"]},
    )
    assert res_fill.correct is True
    assert res_fill.evaluator == "ast"

    # 5. coding_problem self-reported weight 0.6
    res_code = evaluate_attempt(
        "coding_problem",
        "PASS: sum_evens",
        {},
        {"expected_output": "PASS: sum_evens"},
    )
    assert res_code.correct is True
    assert res_code.evaluator == "self_reported"
    assert res_code.evidence_weight == 0.6

    # 6. explain_code AI rubric
    ai_rubric = FakeAI(
        json.dumps(
            {
                "checklist": [
                    {"item": "Point 1", "met": True, "reason": "Covered."},
                    {"item": "Point 2", "met": False, "reason": "Missing."},
                ],
                "feedback": "Cover point 2 as well.",
                "misconception_code": None,
            }
        )
    )
    res_exp = evaluate_attempt(
        "explain_code",
        "It does point 1.",
        {"question": "Explain", "code": "x = 1"},
        {"checklist": ["Point 1", "Point 2"]},
        ai=ai_rubric,
    )
    assert res_exp.correct is False
    assert res_exp.score == 0.5
    assert res_exp.evaluator == "ai_rubric"
    assert res_exp.evidence_weight == 0.5


def test_t08_invalid_generated_exercise_falls_back_to_seed() -> None:
    db = FakeSupabase()
    # Invalid Python syntax in generated predict_output code -> must discard and serve seed.
    bad_ai = FakeAI(
        json.dumps(
            {
                "type": "predict_output",
                "concept_code": "variables_and_types",
                "difficulty": 1,
                "prompt": {"question": "What prints?", "code": "def broken(:"},
                "answer_key": {"expected_output": "1"},
            }
        )
    )
    client = _make_client(db, bad_ai)
    resp = client.post(
        "/v1/exercises",
        json={
            "concept_code": "variables_and_types",
            "type": "predict_output",
            "source": "generated",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["fallback"] is True
    assert data["exercise"]["source"] == "seed"
    assert "exercise library" in data["reason"].lower()
    assert "seed" not in data["reason"].lower()
    assert "answer_key" not in data["exercise"]


def test_generated_exercise_reports_generated_source() -> None:
    db = FakeSupabase()
    good_ai = FakeAI(
        json.dumps(
            {
                "type": "predict_output",
                "concept_code": "variables_and_types",
                "difficulty": 1,
                "prompt": {"question": "What prints?", "code": "x = 2\nprint(x + 1)"},
                "answer_key": {"expected_output": "3"},
            }
        )
    )
    client = _make_client(db, good_ai)
    resp = client.post(
        "/v1/exercises",
        json={
            "concept_code": "variables_and_types",
            "type": "predict_output",
            "source": "generated",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["fallback"] is False
    assert data["exercise"]["source"] == "generated"
    assert "answer_key" not in data["exercise"]


def test_unavailable_curated_exercise_does_not_substitute() -> None:
    db = FakeSupabase()
    client = _make_client(db, FakeAI("{}"))
    resp = client.post(
        "/v1/exercises",
        json={
            "concept_code": "variables_and_types",
            "type": "coding_problem",
            "source": "seed",
        },
    )
    assert resp.status_code == 404
    detail = resp.json()["error"]["message"]
    assert "no exercise library items" in detail.lower()
    assert "ai-generated" in detail.lower()
    assert "seed" not in detail.lower()


def test_t10_idempotent_attempt_submit() -> None:
    db = FakeSupabase()
    client = _make_client(db, FakeAI("{}"))
    payload = {"answer": "5", "idempotency_key": "11111111-1111-4111-8111-111111111111"}

    r1 = client.post("/v1/exercises/10000000-0000-4000-8000-000000000101/attempts", json=payload)
    r2 = client.post("/v1/exercises/10000000-0000-4000-8000-000000000101/attempts", json=payload)

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["duplicate"] is False
    assert r2.json()["duplicate"] is True
    assert r1.json()["attempt"]["id"] == r2.json()["attempt"]["id"]
    assert len(db.attempts) == 1
    assert len(db.evidence) == 1


def _add_explain_code_exercise(db: FakeSupabase) -> str:
    ex_id = "10000000-0000-4000-8000-000000000202"
    db.exercises.append(
        {
            "id": ex_id,
            "owner_id": None,
            "concept_code": "variables_and_types",
            "type": "explain_code",
            "difficulty": 1,
            "prompt": {"question": "Explain this code.", "code": "x = 5\nprint(x)"},
            "source": "seed",
        }
    )
    db.keys[ex_id] = {
        "checklist": ["Mentions assigning 5 to x", "Mentions printing x"],
        "explanation": "Assigns 5 to x and prints it.",
    }
    return ex_id


def test_explain_code_propagates_429_ai_quota() -> None:
    db = FakeSupabase()
    ex_id = _add_explain_code_exercise(db)
    quota_err = AppError(
        429,
        "AI_QUOTA",
        "AI limit reached. Try again later.",
        retry_after=60,
    )
    client = _make_client(db, FakeAI("", error=quota_err))
    resp = client.post(
        f"/v1/exercises/{ex_id}/attempts",
        json={
            "answer": "It assigns 5 to x and prints it.",
            "idempotency_key": "22222222-2222-4222-8222-222222222221",
        },
    )
    assert resp.status_code == 429
    assert resp.headers.get("Retry-After") == "60"
    err = resp.json()["error"]
    assert err["code"] == "AI_QUOTA"
    assert err["message"] == "AI limit reached. Try again later."
    assert err["retry_after"] == 60
    assert len(db.attempts) == 0


def test_explain_code_propagates_503_ai_unavailable() -> None:
    db = FakeSupabase()
    ex_id = _add_explain_code_exercise(db)
    unavail_err = AppError(503, "AI_UNAVAILABLE", "AI service is unavailable.")
    client = _make_client(db, FakeAI("", error=unavail_err))
    resp = client.post(
        f"/v1/exercises/{ex_id}/attempts",
        json={
            "answer": "It assigns 5 to x and prints it.",
            "idempotency_key": "22222222-2222-4222-8222-222222222222",
        },
    )
    assert resp.status_code == 503
    err = resp.json()["error"]
    assert err["code"] == "AI_UNAVAILABLE"
    assert err["message"] == "AI service is unavailable."
    assert len(db.attempts) == 0


def test_explain_code_invalid_ai_output_returns_503_ai_invalid_output() -> None:
    db = FakeSupabase()
    ex_id = _add_explain_code_exercise(db)
    client = _make_client(db, FakeAI("not valid json at all"))
    resp = client.post(
        f"/v1/exercises/{ex_id}/attempts",
        json={
            "answer": "It assigns 5 to x and prints it.",
            "idempotency_key": "22222222-2222-4222-8222-222222222223",
        },
    )
    assert resp.status_code == 503
    err = resp.json()["error"]
    assert err["code"] == "AI_INVALID_OUTPUT"
    assert err["message"] == "Couldn't check your explanation right now. Please try again."
    assert len(db.attempts) == 0
