from typing import Any

from fastapi.testclient import TestClient

from app.auth import AuthenticatedUser, get_token_verifier
from app.config import Settings, get_settings
from app.errors import AppError
from app.main import create_app
from app.routes.health import get_supabase_client


class FakeSupabaseClient:
    def __init__(self, reachable: bool = True) -> None:
        self._reachable = reachable

    async def check_reachable(self) -> bool:
        return self._reachable

    async def get_profile(self, user_id: str, user_token: str) -> dict[str, Any] | None:
        return {"user_id": user_id, "self_level": "beginner"}

    async def upsert_profile(self, user_id: str, self_level: str = "beginner") -> dict[str, Any]:
        return {"user_id": user_id, "self_level": self_level}

    async def list_concepts(self, user_token: str) -> list[dict[str, Any]]:
        return [
            {
                "code": "variables_and_types",
                "name": "Variables and types",
                "sort_order": 1,
                "prerequisites": [],
            }
        ]


class FakeVerifier:
    def __init__(self, mode: str = "valid") -> None:
        self._mode = mode

    def verify(self, token: str) -> AuthenticatedUser:
        if self._mode == "expired" or token == "expired-token":
            raise AppError(401, "UNAUTHENTICATED", "Session expired. Sign in again.")
        if token != "valid-token":
            raise AppError(401, "UNAUTHENTICATED", "Invalid authentication token.")
        return AuthenticatedUser(user_id="user-123", token=token)


def _make_settings(ai_key: str = "fake-key") -> Settings:
    return Settings(
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="sb_publishable_test",
        supabase_secret_key="sb_secret_test",
        gemini_api_key=ai_key,
    )


def test_health_ok() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: _make_settings()
    app.dependency_overrides[get_supabase_client] = lambda: FakeSupabaseClient(reachable=True)

    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "ai_configured": True,
        "db_reachable": True,
    }


def test_health_degraded_when_ai_missing_or_db_down() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: _make_settings(ai_key="")
    app.dependency_overrides[get_supabase_client] = lambda: FakeSupabaseClient(reachable=False)

    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "ai_configured": False,
        "db_reachable": False,
    }


def test_profile_requires_bearer_token() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: _make_settings()
    app.dependency_overrides[get_token_verifier] = lambda: FakeVerifier()
    app.dependency_overrides[get_supabase_client] = lambda: FakeSupabaseClient()

    client = TestClient(app)
    resp = client.get("/v1/profile")
    assert resp.status_code == 401
    body = resp.json()
    assert body["error"]["code"] == "UNAUTHENTICATED"
    assert "request_id" in body["error"]


def test_profile_rejects_expired_token_and_accepts_refreshed_token() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: _make_settings()
    app.dependency_overrides[get_token_verifier] = lambda: FakeVerifier()
    app.dependency_overrides[get_supabase_client] = lambda: FakeSupabaseClient()

    client = TestClient(app)
    expired_resp = client.get(
        "/v1/profile", headers={"Authorization": "Bearer expired-token"}
    )
    assert expired_resp.status_code == 401
    assert expired_resp.json()["error"]["code"] == "UNAUTHENTICATED"

    valid_resp = client.get(
        "/v1/profile", headers={"Authorization": "Bearer valid-token"}
    )
    assert valid_resp.status_code == 200
    data = valid_resp.json()
    assert data["self_level"] == "beginner"
    assert data["concepts"][0]["code"] == "variables_and_types"
    assert data["concepts"][0]["status"] == "not_seen"
