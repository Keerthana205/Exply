from typing import Any
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient

from app.auth import AuthenticatedUser, get_token_verifier
from app.config import Settings, get_settings
from app.errors import AppError
from app.main import create_app


class FakeVerifier:
    def verify(self, token: str) -> AuthenticatedUser:
        if token == "expired-token":
            raise AppError(401, "UNAUTHENTICATED", "Session expired.")
        if token != "recovery-token":
            raise AppError(401, "UNAUTHENTICATED", "Invalid token.")
        return AuthenticatedUser(user_id="user-rec-1", token=token)


def _make_settings() -> Settings:
    return Settings(
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="sb_publishable_test",
        supabase_secret_key="sb_secret_test",
        gemini_api_key="fake-key",
    )


def _make_app() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = _make_settings
    app.dependency_overrides[get_token_verifier] = FakeVerifier
    return TestClient(app)


def test_recover_forwards_redirect_and_pkce_and_is_non_enumerating() -> None:
    captured: dict[str, Any] = {}

    def fake_post(url: str, headers: dict[str, str], json: dict[str, str], timeout: float):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.content = b"{}"
        mock_resp.headers = {"content-type": "application/json"}
        return mock_resp

    client = _make_app()
    with patch("app.routes.auth_proxy.httpx.post", side_effect=fake_post):
        resp = client.post(
            "/v1/auth/recover",
            json={
                "email": "learner@example.com",
                "redirect_to": "vscode://exply-local.exply/auth-callback",
                "code_challenge": "challenge-abc",
                "code_challenge_method": "s256",
            },
        )

    assert resp.status_code == 200
    assert resp.json()["msg"] == "A password reset link has been sent to your email."
    assert "redirect_to=vscode%3A%2F%2Fexply-local.exply%2Fauth-callback" in captured["url"]
    assert captured["headers"]["apikey"] == "sb_publishable_test"
    assert captured["json"]["code_challenge"] == "challenge-abc"
    assert captured["json"]["code_challenge_method"] == "s256"


def test_recover_rejects_unallowed_redirect_url() -> None:
    client = _make_app()
    resp = client.post(
        "/v1/auth/recover",
        json={
            "email": "learner@example.com",
            "redirect_to": "https://evil.example/steal",
        },
    )
    assert resp.status_code == 400


def test_pkce_exchange_forwards_to_supabase() -> None:
    captured: dict[str, Any] = {}

    def fake_post(url: str, headers: dict[str, str], json: dict[str, str], timeout: float):
        captured["url"] = url
        captured["json"] = json
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.content = b'{"access_token":"tok","refresh_token":"ref"}'
        mock_resp.headers = {"content-type": "application/json"}
        return mock_resp

    client = _make_app()
    with patch("app.routes.auth_proxy.httpx.post", side_effect=fake_post):
        resp = client.post(
            "/v1/auth/exchange",
            json={"auth_code": "code-123", "code_verifier": "ver-456"},
        )

    assert resp.status_code == 200
    assert captured["url"].endswith("/auth/v1/token?grant_type=pkce")
    assert captured["json"] == {"auth_code": "code-123", "code_verifier": "ver-456"}


def test_update_password_requires_auth_and_min_length() -> None:
    client = _make_app()
    unauth = client.post("/v1/auth/update-password", json={"password": "newpassword1"})
    assert unauth.status_code == 401

    short = client.post(
        "/v1/auth/update-password",
        headers={"Authorization": "Bearer recovery-token"},
        json={"password": "123"},
    )
    assert short.status_code == 422


def test_update_password_success_uses_user_token_not_secret_key() -> None:
    captured: dict[str, Any] = {}

    def fake_put(url: str, headers: dict[str, str], json: dict[str, str], timeout: float):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.content = b'{"id":"user-rec-1"}'
        mock_resp.headers = {"content-type": "application/json"}
        return mock_resp

    client = _make_app()
    with patch("app.routes.auth_proxy.httpx.put", side_effect=fake_put):
        resp = client.post(
            "/v1/auth/update-password",
            headers={"Authorization": "Bearer recovery-token"},
            json={"password": "NewStrongPassword!"},
        )

    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    assert captured["url"] == "https://example.supabase.co/auth/v1/user"
    assert captured["headers"]["apikey"] == "sb_publishable_test"
    assert captured["headers"]["Authorization"] == "Bearer recovery-token"
    assert captured["json"] == {"password": "NewStrongPassword!"}


def test_update_password_handles_upstream_failure() -> None:
    client = _make_app()
    with patch(
        "app.routes.auth_proxy.httpx.put",
        side_effect=httpx.ConnectError("network down"),
    ):
        resp = client.post(
            "/v1/auth/update-password",
            headers={"Authorization": "Bearer recovery-token"},
            json={"password": "NewStrongPassword!"},
        )
    assert resp.status_code == 502
