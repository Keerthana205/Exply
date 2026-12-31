import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth import AuthenticatedUser, get_token_verifier
from app.config import Settings, get_settings
from app.errors import AppError
from app.main import create_app
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import UserRateLimiter
from app.services.traceback_parser import parse_traceback, truncate_error_text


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
        self.hints: list[dict[str, Any]] = []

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
            {"user_id": user_id, "concept_code": concept_code, "kind": kind}
        )

    async def list_hints(
        self,
        user_id: str,
        user_token: str,
        session_id: str | None = None,
        exercise_id: str | None = None,
    ) -> list[dict[str, Any]]:
        return [
            h
            for h in self.hints
            if h["user_id"] == user_id
            and h["session_id"] == session_id
            and h["exercise_id"] == exercise_id
        ]

    async def save_hint(
        self,
        user_id: str,
        level: int,
        content: str,
        session_id: str | None = None,
        exercise_id: str | None = None,
    ) -> dict[str, Any]:
        hint = {
            "id": f"hint-{len(self.hints) + 1}",
            "user_id": user_id,
            "session_id": session_id,
            "exercise_id": exercise_id,
            "level": level,
            "content": content,
        }
        self.hints.append(hint)
        return hint


class FakeAI:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []

    def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
        self.prompts.append(prompt)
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


SAMPLE_TRACEBACKS = [
    (
        'File "a.py", line 4\nRecursionError: maximum recursion depth exceeded',
        "RecursionError",
        4,
        "recursion",
    ),
    (
        'File "b.py", line 12\nZeroDivisionError: division by zero',
        "ZeroDivisionError",
        12,
        "operators_and_expressions",
    ),
    (
        'File "c.py", line 7\nIndexError: list index out of range',
        "IndexError",
        7,
        "lists",
    ),
    (
        "File \"d.py\", line 9\nKeyError: 'name'",
        "KeyError",
        9,
        "dicts_and_sets",
    ),
    (
        'File "e.py", line 2\nTypeError: unsupported operand type(s)',
        "TypeError",
        2,
        "variables_and_types",
    ),
    (
        'File "f.py", line 15\nValueError: invalid literal for int()',
        "ValueError",
        15,
        "variables_and_types",
    ),
    (
        "File \"g.py\", line 3\nNameError: name 'x' is not defined",
        "NameError",
        3,
        "scope",
    ),
    (
        'File "h.py", line 8\nUnboundLocalError: cannot access local variable',
        "UnboundLocalError",
        8,
        "scope",
    ),
    (
        "File \"i.py\", line 21\nAttributeError: 'Dog' object has no attribute",
        "AttributeError",
        21,
        "basic_classes",
    ),
    (
        "File \"j.py\", line 6\nSyntaxError: expected ':'",
        "SyntaxError",
        6,
        None,
    ),
]


@pytest.mark.parametrize("tb,exc_type,line_no,concept", SAMPLE_TRACEBACKS)
def test_traceback_parser_samples(
    tb: str, exc_type: str, line_no: int, concept: str | None
) -> None:
    parsed = parse_traceback(tb)
    assert parsed.exception_type == exc_type
    assert parsed.line_number == line_no
    assert parsed.suggested_concept == concept


def test_truncate_error_text_keeps_end() -> None:
    raw = "A" * 5000 + "RecursionError: maximum recursion depth exceeded"
    truncated = truncate_error_text(raw, max_chars=200)
    assert len(truncated) == 200
    assert truncated.endswith("RecursionError: maximum recursion depth exceeded")


def test_t19_debug_recursion_traceback_labelled_runtime_error() -> None:
    db = FakeSupabase()
    ai = FakeAI(
        responses=[
            json.dumps(
                {
                    "meaning": "The function kept calling itself too many times.",
                    "likely_cause": "Missing reachable base case.",
                    "line": 3,
                    "question": "When should countdown stop calling itself?",
                    "prevention": "Check your base case before running recursive code.",
                    "concept_codes": [],
                    "certainty": "likely",
                }
            )
        ]
    )
    client = _make_client(db, ai)
    resp = client.post(
        "/v1/debug",
        headers={"Authorization": "Bearer valid-token"},
        json={
            "source": "runtime",
            "error_text": (
                "Traceback (most recent call last):\n"
                '  File "rec.py", line 3\n'
                "RecursionError: maximum recursion depth exceeded"
            ),
            "code_excerpt": "def countdown(n):\n    print(n)\n    countdown(n - 1)",
            "excerpt_start_line": 1,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["source_label"] == "Runtime error"
    assert "recursion" in data["diagnosis"]["concept_codes"]
    assert data["diagnosis"]["line"] == 3


def test_debug_diagnostic_labelled_editor_diagnostic() -> None:
    db = FakeSupabase()
    ai = FakeAI(
        responses=[
            json.dumps(
                {
                    "meaning": "Missing colon after if condition.",
                    "likely_cause": "Incomplete if header.",
                    "line": 2,
                    "question": "What symbol ends an if statement line in Python?",
                    "prevention": "Check block headers before saving.",
                    "concept_codes": ["conditionals"],
                    "certainty": "likely",
                }
            )
        ]
    )
    client = _make_client(db, ai)
    resp = client.post(
        "/v1/debug",
        headers={"Authorization": "Bearer valid-token"},
        json={
            "source": "diagnostic",
            "error_text": "Expected ':' (line 2)",
            "code_excerpt": "x = 5\nif x > 3\n    print(x)",
            "excerpt_start_line": 1,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["source_label"] == "Editor diagnostic"


def test_t09_hints_in_order_and_409_on_skipped_level_and_level5_confirm() -> None:
    db = FakeSupabase()
    db.sessions["sess-1"] = {
        "id": "sess-1",
        "user_id": "user-1",
        "kind": "debug",
        "title": "Debug: RecursionError",
        "code_context": "def f(n): return f(n-1)",
        "stuck_count": 0,
    }
    ai = FakeAI(
        responses=[
            json.dumps({"level": 1, "content": "What stops f(n)?"}),
            json.dumps({"level": 2, "content": "Every recursive function needs a base case."}),
            json.dumps(
                {
                    "level": 3,
                    "content": "Example:\n```python\nif n == 0:\n    return 0\n```",
                }
            ),
            json.dumps({"level": 4, "content": "Check n <= 0 before recursing."}),
            json.dumps({"level": 5, "content": "Add `if n <= 0: return 0` at the top of f."}),
        ]
    )
    client = _make_client(db, ai)
    headers = {"Authorization": "Bearer valid-token"}

    r1 = client.post(
        "/v1/hints",
        headers=headers,
        json={"session_id": "sess-1", "expected_level": 1},
    )
    assert r1.status_code == 200
    assert r1.json()["level"] == 1

    # T-09: request level 3 after level 1 -> 409
    r_skip = client.post(
        "/v1/hints",
        headers=headers,
        json={"session_id": "sess-1", "expected_level": 3},
    )
    assert r_skip.status_code == 409
    assert r_skip.json()["error"]["code"] == "CONFLICT"

    for lvl in (2, 3, 4):
        rl = client.post(
            "/v1/hints",
            headers=headers,
            json={"session_id": "sess-1", "expected_level": lvl},
        )
        assert rl.status_code == 200
        assert rl.json()["level"] == lvl

    # Level 5 without confirm_full -> 400
    r5_denied = client.post(
        "/v1/hints",
        headers=headers,
        json={"session_id": "sess-1", "expected_level": 5, "confirm_full": False},
    )
    assert r5_denied.status_code == 400

    # Level 5 with confirm_full -> 200
    r5_ok = client.post(
        "/v1/hints",
        headers=headers,
        json={"session_id": "sess-1", "expected_level": 5, "confirm_full": True},
    )
    assert r5_ok.status_code == 200
    assert r5_ok.json()["level"] == 5
    assert len(db.hints) == 5
