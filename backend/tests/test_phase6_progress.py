"""Phase 6 dashboard and delete-data tests."""

from typing import Any

from fastapi.testclient import TestClient

from app.auth import AuthenticatedUser, require_user
from app.main import create_app
from app.routes.health import get_supabase_client


class FakeProgressSupabase:
    def __init__(
        self,
        *,
        evidence_by_user: dict[str, list[dict[str, Any]]] | None = None,
        empty: bool = False,
    ) -> None:
        self.deleted_user_ids: list[str] = []
        self.upserted_mis_rows: list[dict[str, Any]] = []
        self.call_counts: dict[str, int] = {}
        self.empty = empty
        self.evidence_by_user = evidence_by_user

    def _count(self, name: str) -> None:
        self.call_counts[name] = self.call_counts.get(name, 0) + 1

    async def list_concepts(self, user_token: str) -> list[dict[str, Any]]:
        self._count("list_concepts")
        return [
            {
                "code": "variables_and_types",
                "name": "Variables and types",
                "sort_order": 1,
                "prerequisites": [],
            },
            {
                "code": "loops",
                "name": "Loops",
                "sort_order": 2,
                "prerequisites": ["variables_and_types"],
            },
        ]

    async def list_misconception_types(self, user_token: str) -> list[dict[str, Any]]:
        self._count("list_misconception_types")
        return [
            {
                "code": "LOOP_OFF_BY_ONE",
                "concept_code": "loops",
                "description": "Thinks range(n) includes n.",
                "remediation": "Remember range stops before stop.",
            }
        ]

    async def list_evidence(
        self, user_id: str, user_token: str, limit: int = 500
    ) -> list[dict[str, Any]]:
        self._count("list_evidence")
        if self.empty:
            return []
        if self.evidence_by_user is not None:
            return list(self.evidence_by_user.get(user_id, []))
        return [
            {
                "id": "e1",
                "concept_code": "loops",
                "kind": "exposure",
                "success": None,
                "weight": 0.0,
                "hint_level": 0,
                "misconception_code": None,
                "source_id": "s1",
                "occurred_at": "2026-01-01T12:00:00Z",
            }
        ]

    async def list_learner_misconceptions(
        self, user_id: str, user_token: str
    ) -> list[dict[str, Any]]:
        self._count("list_learner_misconceptions")
        return []

    async def upsert_concept_states(self, rows: list[dict[str, Any]]) -> None:
        self._count("upsert_concept_states")
        return None

    async def upsert_learner_misconceptions(self, rows: list[dict[str, Any]]) -> None:
        self._count("upsert_learner_misconceptions")
        self.upserted_mis_rows.extend(rows)
        return None

    async def list_attempts(
        self, user_id: str, user_token: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        self._count("list_attempts")
        if self.empty:
            return []
        return [
            {
                "id": "att-1",
                "exercise_id": "ex-1",
                "correct": True,
                "score": 1.0,
                "evaluator": "exact",
                "max_hint_level": 0,
                "created_at": "2026-01-01T12:05:00Z",
            }
        ]

    async def list_sessions(
        self, user_id: str, user_token: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        self._count("list_sessions")
        if self.empty:
            return []
        return [
            {
                "id": "sess-1",
                "kind": "explain",
                "title": "Explain sample.py",
                "updated_at": "2026-01-01T12:00:00Z",
            }
        ]

    async def get_session(
        self, user_id: str, user_token: str, session_id: str
    ) -> dict[str, Any] | None:
        if session_id == "sess-1" and user_id == "user-42":
            return {
                "id": "sess-1",
                "kind": "explain",
                "title": "Explain sample.py",
                "code_context": "x = 1\nprint(x)",
                "stuck_count": 0,
                "created_at": "2026-01-01T12:00:00Z",
                "updated_at": "2026-01-01T12:05:00Z",
            }
        return None

    async def list_messages(
        self, user_id: str, user_token: str, session_id: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        return [
            {
                "id": "m1",
                "role": "user",
                "content": {"text": "Explain sample.py"},
                "created_at": "2026-01-01T12:00:00Z",
            },
            {
                "id": "m2",
                "role": "assistant",
                "content": {"move": "explain", "message": "Assigns 1 to x and prints it."},
                "created_at": "2026-01-01T12:01:00Z",
            },
        ]

    async def delete_user_learning_data(self, user_id: str) -> None:
        self.deleted_user_ids.append(user_id)

    async def delete_user_account(self, user_id: str) -> None:
        self.deleted_user_ids.append(f"account:{user_id}")


def _client(fake: FakeProgressSupabase) -> TestClient:
    app = create_app()
    app.dependency_overrides[require_user] = lambda: AuthenticatedUser(
        user_id="user-42", token="tok"
    )
    app.dependency_overrides[get_supabase_client] = lambda: fake
    return TestClient(app)


def test_get_progress_returns_dashboard_shape() -> None:
    fake = FakeProgressSupabase()
    client = _client(fake)
    resp = client.get("/v1/progress")
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"]["total_concepts"] == 2
    assert data["summary"]["exposed"] == 1
    assert data["summary"]["total_attempts"] == 1
    assert data["summary"]["total_sessions"] == 1
    assert len(data["concepts"]) == 2
    assert len(data["recommendations"]) >= 1
    assert len(data["history"]) == 1
    assert len(data["sessions"]) == 1


def test_t20_delete_my_data_requires_confirmation() -> None:
    fake = FakeProgressSupabase()
    client = _client(fake)

    bad = client.request("DELETE", "/v1/profile/data", json={"confirm": "nope"})
    assert bad.status_code == 400
    assert fake.deleted_user_ids == []

    ok = client.request("DELETE", "/v1/profile/data", json={"confirm": "DELETE"})
    assert ok.status_code == 204
    assert fake.deleted_user_ids == ["user-42"]


def test_get_session_detail_restores_owned_session_and_404s_missing() -> None:
    fake = FakeProgressSupabase()
    client = _client(fake)

    ok = client.get("/v1/sessions/sess-1")
    assert ok.status_code == 200
    data = ok.json()
    assert data["session"]["id"] == "sess-1"
    assert [m["id"] for m in data["messages"]] == ["m1", "m2"]

    missing = client.get("/v1/sessions/does-not-exist")
    assert missing.status_code == 404


def test_delete_my_account_requires_confirmation() -> None:
    fake = FakeProgressSupabase()
    client = _client(fake)

    bad = client.request("DELETE", "/v1/profile/account", json={"confirm": "no"})
    assert bad.status_code == 400
    assert fake.deleted_user_ids == []

    ok = client.request("DELETE", "/v1/profile/account", json={"confirm": "DELETE"})
    assert ok.status_code == 204
    assert fake.deleted_user_ids == ["account:user-42"]


def test_get_progress_does_not_duplicate_concepts_or_evidence_fetches() -> None:
    fake = FakeProgressSupabase()
    client = _client(fake)

    resp = client.get("/v1/progress")
    assert resp.status_code == 200
    assert fake.call_counts == {
        "list_concepts": 1,
        "list_misconception_types": 1,
        "list_evidence": 1,
        "list_learner_misconceptions": 1,
        "list_attempts": 1,
        "list_sessions": 1,
        "upsert_concept_states": 1,
        "upsert_learner_misconceptions": 1,
    }


def test_get_progress_handles_empty_data_and_isolates_users() -> None:
    empty_fake = FakeProgressSupabase(empty=True)
    empty_resp = _client(empty_fake).get("/v1/progress")
    assert empty_resp.status_code == 200
    empty_data = empty_resp.json()
    assert empty_data["summary"]["not_seen"] == 2
    assert empty_data["summary"]["exposed"] == 0
    assert empty_data["history"] == []
    assert empty_data["sessions"] == []

    iso_fake = FakeProgressSupabase(
        evidence_by_user={
            "user-a": [
                {
                    "id": "ea",
                    "concept_code": "loops",
                    "kind": "exposure",
                    "success": None,
                    "weight": 0.0,
                    "hint_level": 0,
                    "misconception_code": None,
                    "source_id": "sa",
                    "occurred_at": "2026-01-01T12:00:00Z",
                }
            ],
            "user-b": [],
        }
    )
    app = create_app()
    app.dependency_overrides[get_supabase_client] = lambda: iso_fake
    app.dependency_overrides[require_user] = lambda: AuthenticatedUser(
        user_id="user-a", token="tok-a"
    )
    resp_a = TestClient(app).get("/v1/progress")

    app.dependency_overrides[require_user] = lambda: AuthenticatedUser(
        user_id="user-b", token="tok-b"
    )
    resp_b = TestClient(app).get("/v1/progress")

    assert resp_a.json()["summary"]["exposed"] == 1
    assert resp_b.json()["summary"]["exposed"] == 0
    assert iso_fake.call_counts["list_concepts"] == 2
    assert iso_fake.call_counts["list_evidence"] == 2


def test_progress_ignores_unknown_misconception_code() -> None:
    fake = FakeProgressSupabase(
        evidence_by_user={
            "user-a": [
                {
                    "id": "e1",
                    "concept_code": "loops",
                    "kind": "attempt",
                    "success": False,
                    "weight": 1.0,
                    "hint_level": 0,
                    "misconception_code": "UNKNOWN_CODE_FROM_MODEL",
                    "source_id": "ex-1",
                    "occurred_at": "2026-01-01T12:00:00Z",
                },
                {
                    "id": "e2",
                    "concept_code": "loops",
                    "kind": "attempt",
                    "success": False,
                    "weight": 1.0,
                    "hint_level": 0,
                    "misconception_code": "LOOP_OFF_BY_ONE",
                    "source_id": "ex-2",
                    "occurred_at": "2026-01-01T12:05:00Z",
                },
            ]
        }
    )
    app = create_app()
    app.dependency_overrides[get_supabase_client] = lambda: fake
    app.dependency_overrides[require_user] = lambda: AuthenticatedUser(
        user_id="user-a", token="tok-a"
    )

    resp = TestClient(app).get("/v1/progress")
    assert resp.status_code == 200
    body = resp.json()
    loops = next(c for c in body["concepts"] if c["code"] == "loops")
    assert loops["status"] == "practising"
    assert [m["code"] for m in body["misconceptions"]] == ["LOOP_OFF_BY_ONE"]
    assert [r["code"] for r in fake.upserted_mis_rows] == ["LOOP_OFF_BY_ONE"]
    assert fake.call_counts["list_misconception_types"] == 1
