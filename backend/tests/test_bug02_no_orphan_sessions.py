import json
from typing import Any

from fastapi.testclient import TestClient

from app.auth import AuthenticatedUser, get_token_verifier
from app.errors import AppError
from app.main import create_app
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import UserRateLimiter


class FakeVerifier:
    def verify(self, token: str) -> AuthenticatedUser:
        return AuthenticatedUser(user_id="user-1", token=token)


class FakeAI:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)

    def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
        return self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]


class FakeSupabase:
    def __init__(
        self,
        *,
        fail_create: bool = False,
        fail_add_message: bool = False,
    ) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.messages: list[dict[str, Any]] = []
        self.evidence: list[dict[str, Any]] = []
        self.deleted_sessions: list[str] = []
        self.fail_create = fail_create
        self.fail_add_message = fail_add_message

    async def create_session(
        self,
        user_id: str,
        kind: str,
        title: str,
        code_context: str | None = None,
    ) -> dict[str, Any]:
        if self.fail_create:
            raise AppError(503, "DB_UNAVAILABLE", "Database is unavailable.")
        sid = f"sess-{len(self.sessions) + 1}"
        row = {
            "id": sid,
            "user_id": user_id,
            "kind": kind,
            "title": title,
            "code_context": code_context,
            "stuck_count": 0,
        }
        self.sessions[sid] = row
        return row

    async def get_session(
        self, user_id: str, user_token: str, session_id: str
    ) -> dict[str, Any] | None:
        row = self.sessions.get(session_id)
        if row and row["user_id"] == user_id:
            return row
        return None

    async def delete_session(self, user_id: str, session_id: str) -> None:
        self.deleted_sessions.append(session_id)
        self.sessions.pop(session_id, None)
        self.messages = [m for m in self.messages if m["session_id"] != session_id]

    async def update_session_stuck_count(
        self, user_id: str, session_id: str, stuck_count: int
    ) -> None:
        if session_id in self.sessions:
            self.sessions[session_id]["stuck_count"] = stuck_count

    async def add_message(
        self,
        user_id: str,
        session_id: str,
        role: str,
        content: dict[str, Any],
    ) -> dict[str, Any]:
        if self.fail_add_message:
            raise AppError(503, "DB_UNAVAILABLE", "Database write failed.")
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

    async def record_evidence(self, **kwargs: Any) -> None:
        self.evidence.append(kwargs)


def _client(db: FakeSupabase, ai: FakeAI) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_token_verifier] = FakeVerifier
    app.dependency_overrides[get_supabase_client] = lambda: db
    app.dependency_overrides[get_ai_client] = lambda: ai
    app.dependency_overrides[get_rate_limiter] = lambda: UserRateLimiter(
        max_calls=100, daily_limit=30
    )
    return TestClient(app)


HEADERS = {"Authorization": "Bearer valid"}


def _valid_explain() -> str:
    return json.dumps(
        {
            "summary": "Sets x to 1.",
            "notes": [{"start_line": 1, "end_line": 1, "what": "Assign", "why": "Store 1"}],
            "flow": ["x = 1"],
            "concept_codes": ["variables_and_types"],
            "check_question": "What is x?",
        }
    )


def _valid_debug() -> str:
    return json.dumps(
        {
            "meaning": "Division by zero.",
            "likely_cause": "Denominator is 0.",
            "line": 1,
            "question": "Why is the denominator zero?",
            "prevention": "Check before dividing.",
            "concept_codes": ["operators_and_expressions"],
            "certainty": "likely",
        }
    )


def _valid_mentor() -> str:
    return json.dumps(
        {
            "move": "question",
            "message": "What does x hold?",
            "learner_stuck": False,
            "concept_codes": ["variables_and_types"],
            "misconception_code": None,
        }
    )


def test_invalid_ai_output_creates_no_session_across_all_three_routes() -> None:
    db = FakeSupabase()
    client = _client(db, FakeAI(["not json", "still bad"]))

    r_exp = client.post(
        "/v1/explain",
        headers=HEADERS,
        json={"code": "x = 1", "file_name": "a.py", "start_line": 1},
    )
    r_dbg = client.post(
        "/v1/debug",
        headers=HEADERS,
        json={"source": "runtime", "error_text": "ZeroDivisionError: division by zero"},
    )
    r_men = client.post(
        "/v1/mentor/turn",
        headers=HEADERS,
        json={"message": "Explain this", "code": "x = 1"},
    )

    for resp in (r_exp, r_dbg, r_men):
        assert resp.status_code == 200
        assert resp.json()["fallback"] is True
        assert resp.json()["session_id"] is None

    assert len(db.sessions) == 0
    assert len(db.messages) == 0
    assert len(db.evidence) == 0


def test_valid_ai_output_creates_exactly_one_session_with_ordered_messages() -> None:
    db = FakeSupabase()
    client = _client(db, FakeAI([_valid_explain()]))

    resp = client.post(
        "/v1/explain",
        headers=HEADERS,
        json={"code": "x = 1", "file_name": "a.py", "start_line": 1},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["fallback"] is False
    assert data["session_id"] in db.sessions
    assert len(db.sessions) == 1
    assert [m["role"] for m in db.messages] == ["user", "assistant"]


def test_existing_session_continues_working_on_valid_and_fallback() -> None:
    db = FakeSupabase()
    db.sessions["existing-1"] = {
        "id": "existing-1",
        "user_id": "user-1",
        "kind": "mentor",
        "title": "Existing chat",
        "code_context": "x = 1",
        "stuck_count": 0,
    }

    # Valid turn on existing session
    client_ok = _client(db, FakeAI([_valid_mentor()]))
    r1 = client_ok.post(
        "/v1/mentor/turn",
        headers=HEADERS,
        json={"session_id": "existing-1", "message": "What happens?"},
    )
    assert r1.status_code == 200
    assert r1.json()["session_id"] == "existing-1"
    assert len(db.sessions) == 1

    # Fallback turn on existing session keeps existing session and ID
    client_bad = _client(db, FakeAI(["bad json", "still bad"]))
    r2 = client_bad.post(
        "/v1/mentor/turn",
        headers=HEADERS,
        json={"session_id": "existing-1", "message": "Still stuck"},
    )
    assert r2.status_code == 200
    assert r2.json()["fallback"] is True
    assert r2.json()["session_id"] == "existing-1"
    assert len(db.sessions) == 1


def test_db_failure_during_create_session_returns_503_cleanly() -> None:
    db = FakeSupabase(fail_create=True)
    client = _client(db, FakeAI([_valid_debug()]))

    resp = client.post(
        "/v1/debug",
        headers=HEADERS,
        json={"source": "runtime", "error_text": "ZeroDivisionError: division by zero"},
    )
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "DB_UNAVAILABLE"
    assert len(db.sessions) == 0
    assert len(db.messages) == 0


def test_db_failure_during_add_message_rolls_back_new_session() -> None:
    db = FakeSupabase(fail_add_message=True)
    client = _client(db, FakeAI([_valid_explain()]))

    resp = client.post(
        "/v1/explain",
        headers=HEADERS,
        json={"code": "x = 1", "file_name": "a.py", "start_line": 1},
    )
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "DB_UNAVAILABLE"
    assert len(db.deleted_sessions) == 1
    assert len(db.sessions) == 0
    assert len(db.messages) == 0
