import asyncio
import json
import threading
import time
from typing import Any

import httpx
import pytest

from app.auth import AuthenticatedUser, get_token_verifier
from app.config import Settings, get_settings
from app.errors import AppError
from app.main import create_app
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import UserRateLimiter


class FakeVerifier:
    def verify(self, token: str) -> AuthenticatedUser:
        return AuthenticatedUser(user_id=token or "user-async", token=token or "user-async")


class FakeSupabase:
    def __init__(self) -> None:
        self._sessions: dict[str, dict[str, Any]] = {}

    async def check_reachable(self) -> bool:
        return True

    async def create_session(
        self,
        user_id: str,
        kind: str,
        title: str,
        code_context: str | None = None,
    ) -> dict[str, Any]:
        sid = f"sess-{len(self._sessions) + 1}"
        row = {"id": sid, "user_id": user_id, "kind": kind, "title": title}
        self._sessions[sid] = row
        return row

    async def add_message(
        self,
        user_id: str,
        session_id: str,
        role: str,
        content: dict[str, Any],
    ) -> dict[str, Any]:
        return {"id": "msg-1", "session_id": session_id, "role": role, "content": content}

    async def record_evidence(self, **kwargs: Any) -> None:
        return None


def _valid_explain_json() -> str:
    return json.dumps(
        {
            "summary": "Assigns 1 to x.",
            "notes": [{"start_line": 1, "end_line": 1, "what": "Sets x", "why": "Stores 1"}],
            "flow": ["Assign x = 1"],
            "concept_codes": ["variables_and_types"],
            "check_question": "What is x?",
        }
    )


def _make_settings() -> Settings:
    return Settings(
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="sb_publishable_test",
        supabase_secret_key="sb_secret_test",
        gemini_api_key="fake-key",
    )


@pytest.mark.anyio
async def test_health_and_usage_stay_responsive_during_slow_ai_call() -> None:
    started = threading.Event()
    release = threading.Event()

    class BlockingAI:
        def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
            started.set()
            assert release.wait(timeout=5.0), "Test timed out waiting to release AI call"
            return _valid_explain_json()

    limiter = UserRateLimiter(max_calls=100, daily_limit=30)
    app = create_app()
    app.dependency_overrides[get_settings] = _make_settings
    app.dependency_overrides[get_token_verifier] = FakeVerifier
    app.dependency_overrides[get_supabase_client] = FakeSupabase
    app.dependency_overrides[get_ai_client] = BlockingAI
    app.dependency_overrides[get_rate_limiter] = lambda: limiter

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ai_task = asyncio.create_task(
            client.post(
                "/v1/explain",
                headers={"Authorization": "Bearer user-1"},
                json={"code": "x = 1", "file_name": "a.py", "start_line": 1},
            )
        )
        try:
            # Wait until the blocking Gemini call is actively inside the worker thread.
            await asyncio.to_thread(started.wait, 5.0)
            assert started.is_set()

            t0 = time.perf_counter()
            health_resp = await client.get("/health")
            usage_resp = await client.get(
                "/v1/usage", headers={"Authorization": "Bearer user-1"}
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000

            assert health_resp.status_code == 200
            assert usage_resp.status_code == 200
            assert usage_resp.json()["daily_used"] == 1
            assert elapsed_ms < 1000.0
        finally:
            release.set()
            ai_resp = await ai_task
        assert ai_resp.status_code == 200
        assert ai_resp.json()["fallback"] is False


@pytest.mark.anyio
async def test_concurrent_ai_requests_run_in_parallel_threads() -> None:
    barrier = threading.Barrier(2, timeout=3.0)

    class ParallelAI:
        def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
            # Both requests must enter generate_text concurrently to pass the barrier.
            barrier.wait()
            return _valid_explain_json()

    app = create_app()
    app.dependency_overrides[get_settings] = _make_settings
    app.dependency_overrides[get_token_verifier] = FakeVerifier
    app.dependency_overrides[get_supabase_client] = FakeSupabase
    app.dependency_overrides[get_ai_client] = ParallelAI
    app.dependency_overrides[get_rate_limiter] = lambda: UserRateLimiter(
        max_calls=100, daily_limit=30
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r1, r2 = await asyncio.gather(
            client.post(
                "/v1/explain",
                headers={"Authorization": "Bearer user-a"},
                json={"code": "x = 1", "file_name": "a.py", "start_line": 1},
            ),
            client.post(
                "/v1/explain",
                headers={"Authorization": "Bearer user-b"},
                json={"code": "y = 2", "file_name": "b.py", "start_line": 1},
            ),
        )

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["fallback"] is False
    assert r2.json()["fallback"] is False


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("err", "expected_status", "expected_code", "expected_retry"),
    [
        (AppError(429, "AI_QUOTA", "Quota hit.", retry_after=42), 429, "AI_QUOTA", "42"),
        (AppError(503, "AI_UNAVAILABLE", "Gemini down."), 503, "AI_UNAVAILABLE", None),
    ],
)
async def test_app_errors_propagate_from_background_thread(
    err: AppError,
    expected_status: int,
    expected_code: str,
    expected_retry: str | None,
) -> None:
    class FailingAI:
        def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
            raise err

    app = create_app()
    app.dependency_overrides[get_settings] = _make_settings
    app.dependency_overrides[get_token_verifier] = FakeVerifier
    app.dependency_overrides[get_supabase_client] = FakeSupabase
    app.dependency_overrides[get_ai_client] = FailingAI
    app.dependency_overrides[get_rate_limiter] = lambda: UserRateLimiter(
        max_calls=100, daily_limit=30
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/v1/explain",
            headers={"Authorization": "Bearer user-err"},
            json={"code": "x = 1", "file_name": "a.py", "start_line": 1},
        )

    assert resp.status_code == expected_status
    assert resp.json()["error"]["code"] == expected_code
    assert resp.json()["error"]["message"] == err.message
    if expected_retry is not None:
        assert resp.headers.get("Retry-After") == expected_retry
        assert resp.json()["error"]["retry_after"] == int(expected_retry)
