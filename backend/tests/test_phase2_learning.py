import json
from typing import Any

from fastapi.testclient import TestClient

from app.ai.redact import redact_secrets
from app.ai.validator import parse_and_validate_explain
from app.auth import AuthenticatedUser, get_token_verifier
from app.config import Settings, get_settings
from app.errors import AppError
from app.main import create_app
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import UserRateLimiter


class FakeVerifier:
    def verify(self, token: str) -> AuthenticatedUser:
        if token != "valid-token":
            raise AppError(401, "UNAUTHENTICATED", "Invalid token.")
        return AuthenticatedUser(user_id="user-1", token=token)


class FakeSupabase:
    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.messages: list[dict[str, Any]] = []
        self.evidence: list[dict[str, Any]] = []

    async def check_reachable(self) -> bool:
        return True

    async def create_session(
        self,
        user_id: str,
        kind: str,
        title: str,
        code_context: str | None = None,
    ) -> dict[str, Any]:
        sid = f"sess-{len(self.sessions) + 1}"
        sess = {
            "id": sid,
            "user_id": user_id,
            "kind": kind,
            "title": title,
            "code_context": code_context,
            "stuck_count": 0,
        }
        self.sessions[sid] = sess
        return sess

    async def get_session(
        self, user_id: str, user_token: str, session_id: str
    ) -> dict[str, Any] | None:
        sess = self.sessions.get(session_id)
        if sess and sess["user_id"] == user_id:
            return sess
        return None

    async def update_session_stuck_count(
        self, user_id: str, session_id: str, stuck_count: int
    ) -> None:
        sess = self.sessions.get(session_id)
        if sess and sess["user_id"] == user_id:
            sess["stuck_count"] = stuck_count

    async def add_message(
        self, user_id: str, session_id: str, role: str, content: dict[str, Any]
    ) -> dict[str, Any]:
        msg = {
            "id": f"msg-{len(self.messages) + 1}",
            "user_id": user_id,
            "session_id": session_id,
            "role": role,
            "content": content,
        }
        self.messages.append(msg)
        return msg

    async def list_messages(
        self, user_id: str, user_token: str, session_id: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        return [
            m
            for m in self.messages
            if m["session_id"] == session_id and m["user_id"] == user_id
        ][-limit:]

    async def record_evidence(
        self,
        user_id: str,
        concept_code: str,
        kind: str,
        source_id: str,
        weight: float = 0.0,
        success: bool | None = None,
        hint_level: int = 0,
        misconception_code: str | None = None,
    ) -> None:
        self.evidence.append(
            {
                "user_id": user_id,
                "concept_code": concept_code,
                "kind": kind,
                "source_id": source_id,
                "weight": weight,
            }
        )


class FakeAI:
    def __init__(self, responses: list[str] | None = None, error: AppError | None = None) -> None:
        self.responses = list(responses or [])
        self.error = error
        self.prompts: list[str] = []

    def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
        self.prompts.append(prompt)
        if self.error is not None:
            raise self.error
        return self.responses.pop(0)


def _make_client(fake_db: FakeSupabase, fake_ai: FakeAI) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="sb_publishable_test",
        supabase_secret_key="sb_secret_test",
        gemini_api_key="test-key",
    )
    app.dependency_overrides[get_token_verifier] = lambda: FakeVerifier()
    app.dependency_overrides[get_supabase_client] = lambda: fake_db
    app.dependency_overrides[get_ai_client] = lambda: fake_ai
    app.dependency_overrides[get_rate_limiter] = lambda: UserRateLimiter(max_calls=100)
    return TestClient(app)


def test_redact_secrets_masks_keys_and_passwords() -> None:
    sample = (
        'api_key = "supersecretvalue123"\n'
        "token = 'sb_secret_abcdefghijklmnop'\n"
        "url = https://example.com\n"
    )
    redacted = redact_secrets(sample)
    assert "supersecretvalue123" not in redacted
    assert "sb_secret_abcdefghijklmnop" not in redacted
    assert "https://example.com" in redacted


def test_validator_rejects_out_of_range_lines_and_drops_unknown_concepts() -> None:
    bad = json.dumps(
        {
            "summary": "s",
            "notes": [{"start_line": 1, "end_line": 10, "what": "w", "why": "y"}],
            "flow": ["step 1"],
            "concept_codes": ["loops", "invented_concept"],
            "check_question": "Why?",
        }
    )
    try:
        parse_and_validate_explain(bad, start_line=1, end_line=3)
        raise AssertionError("Expected ValueError")
    except ValueError:
        pass

    good = json.dumps(
        {
            "summary": "Loop prints items.",
            "notes": [{"start_line": 2, "end_line": 3, "what": "Iterates", "why": "Prints each"}],
            "flow": ["start", "loop"],
            "concept_codes": ["loops", "invented_concept"],
            "check_question": "What prints first?",
        }
    )
    parsed = parse_and_validate_explain(good, start_line=2, end_line=3)
    assert parsed.concept_codes == ["loops"]


def test_explain_happy_path_records_exposure_evidence() -> None:
    db = FakeSupabase()
    valid_json = json.dumps(
        {
            "summary": "Adds two numbers.",
            "notes": [
                {
                    "start_line": 5,
                    "end_line": 5,
                    "what": "Assigns sum",
                    "why": "Stores total",
                }
            ],
            "flow": ["Compute a + b", "Store in c"],
            "concept_codes": ["variables_and_types", "operators_and_expressions"],
            "check_question": "What is c if a=2 and b=3?",
        }
    )
    ai = FakeAI(responses=[valid_json])
    client = _make_client(db, ai)

    resp = client.post(
        "/v1/explain",
        headers={"Authorization": "Bearer valid-token"},
        json={
            "code": "c = a + b",
            "start_line": 5,
            "file_name": "demo.py",
            "question": "How does this work?",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["fallback"] is False
    assert data["explanation"]["notes"][0]["start_line"] == 5
    assert len(db.evidence) == 2
    assert all(e["kind"] == "exposure" and e["weight"] == 0.0 for e in db.evidence)


def test_explain_rejects_oversized_selection() -> None:
    db = FakeSupabase()
    ai = FakeAI()
    client = _make_client(db, ai)

    too_many_lines = "\n".join(["x = 1"] * 201)
    resp = client.post(
        "/v1/explain",
        headers={"Authorization": "Bearer valid-token"},
        json={"code": too_many_lines, "start_line": 1, "file_name": "big.py"},
    )
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "TOO_LARGE"
    assert len(ai.prompts) == 0


def test_t06_invalid_json_twice_returns_fallback_and_no_evidence() -> None:
    db = FakeSupabase()
    ai = FakeAI(responses=["not json", "still not json"])
    client = _make_client(db, ai)

    resp = client.post(
        "/v1/explain",
        headers={"Authorization": "Bearer valid-token"},
        json={"code": "x = 1", "start_line": 1, "file_name": "test.py"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["fallback"] is True
    assert data["explanation"] is None
    assert len(ai.prompts) == 2
    assert len(db.evidence) == 0


def test_t07_ai_quota_returns_429_without_retry() -> None:
    db = FakeSupabase()
    ai = FakeAI(
        error=AppError(429, "AI_QUOTA", "AI limit reached. Try again later.", retry_after=60)
    )
    client = _make_client(db, ai)

    resp = client.post(
        "/v1/explain",
        headers={"Authorization": "Bearer valid-token"},
        json={"code": "x = 1", "start_line": 1, "file_name": "test.py"},
    )
    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "AI_QUOTA"
    assert len(ai.prompts) == 1
    assert len(db.evidence) == 0


def test_mentor_stuck_twice_triggers_direct_explanation_and_just_explain() -> None:
    db = FakeSupabase()
    ai = FakeAI(
        responses=[
            json.dumps(
                {
                    "message": "What should happen first?",
                    "move": "question",
                    "learner_stuck": True,
                    "concept_codes": ["loops"],
                    "misconception_code": None,
                }
            ),
            json.dumps(
                {
                    "message": "What value does i take?",
                    "move": "question",
                    "learner_stuck": True,
                    "concept_codes": ["loops"],
                    "misconception_code": None,
                }
            ),
            json.dumps(
                {
                    "message": "A for loop visits each item in order.",
                    "move": "explain",
                    "learner_stuck": False,
                    "concept_codes": ["loops"],
                    "misconception_code": None,
                }
            ),
            json.dumps(
                {
                    "message": "Direct explanation on request.",
                    "move": "explain",
                    "learner_stuck": False,
                    "concept_codes": ["loops"],
                    "misconception_code": None,
                }
            ),
        ]
    )
    client = _make_client(db, ai)
    headers = {"Authorization": "Bearer valid-token"}

    r1 = client.post(
        "/v1/mentor/turn",
        headers=headers,
        json={"message": "idk", "just_explain": False},
    )
    assert r1.status_code == 200
    sid = r1.json()["session_id"]
    assert "ask_question" in ai.prompts[0]

    r2 = client.post(
        "/v1/mentor/turn",
        headers=headers,
        json={"message": "still lost", "session_id": sid, "just_explain": False},
    )
    assert r2.status_code == 200
    assert "ask_question" in ai.prompts[1]
    assert db.sessions[sid]["stuck_count"] == 2

    r3 = client.post(
        "/v1/mentor/turn",
        headers=headers,
        json={"message": "help", "session_id": sid, "just_explain": False},
    )
    assert r3.status_code == 200
    assert "explain_directly" in ai.prompts[2]
    assert db.sessions[sid]["stuck_count"] == 0

    r4 = client.post(
        "/v1/mentor/turn",
        headers=headers,
        json={"message": "explain", "session_id": sid, "just_explain": True},
    )
    assert r4.status_code == 200
    assert "explain_directly" in ai.prompts[3]
