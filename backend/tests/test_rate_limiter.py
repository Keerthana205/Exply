import threading
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth import AuthenticatedUser, get_token_verifier
from app.errors import AppError
from app.main import create_app
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import UserRateLimiter


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeVerifier:
    def verify(self, token: str) -> AuthenticatedUser:
        return AuthenticatedUser(user_id=token, token=token)


class FakeAI:
    def generate_text(self, prompt: str, temperature: float = 0.0) -> str:
        return "{}"


class FakeSupabase:
    async def list_exercises(
        self,
        user_token: str,
        concept_code: str | None = None,
        exercise_type: str | None = None,
        difficulty: int | None = None,
        source: str | None = None,
    ) -> list[dict[str, Any]]:
        return [
            {
                "id": "seed-1",
                "concept_code": "variables_and_types",
                "type": "predict_output",
                "difficulty": 1,
                "source": "seed",
                "prompt": {"question": "What prints?", "code": "print(1)"},
            }
        ]


def test_independent_quotas_for_two_users() -> None:
    clock = FakeClock()
    limiter = UserRateLimiter(max_calls=100, daily_limit=30, clock=clock)

    for _ in range(30):
        limiter.check("user-a")

    with pytest.raises(AppError) as exc_info:
        limiter.check("user-a")
    assert exc_info.value.status_code == 429

    # user-b still has a full 30-request quota
    limiter.check("user-b")
    assert limiter.get_usage("user-a")["daily_used"] == 30
    assert limiter.get_usage("user-b")["daily_used"] == 1


def test_thirty_requests_allowed_and_thirty_first_rejected() -> None:
    clock = FakeClock()
    limiter = UserRateLimiter(max_calls=100, daily_limit=30, clock=clock)

    for i in range(30):
        limiter.check("user-1")
        assert limiter.get_usage("user-1")["daily_used"] == i + 1

    with pytest.raises(AppError) as exc_info:
        limiter.check("user-1")
    assert exc_info.value.status_code == 429
    assert exc_info.value.code == "AI_QUOTA"
    assert exc_info.value.retry_after == 86400


def test_expired_request_frees_slot_after_86400_seconds() -> None:
    clock = FakeClock(start=0.0)
    limiter = UserRateLimiter(max_calls=100, daily_limit=30, clock=clock)

    # First call at t=0, remaining 29 calls at t=100
    limiter.check("user-1")
    clock.advance(100.0)
    for _ in range(29):
        limiter.check("user-1")

    with pytest.raises(AppError):
        limiter.check("user-1")

    # Just before 86400s expires: still blocked, ceil rounds 0.2s -> 1s
    clock.advance(86300.0 - 0.2)
    with pytest.raises(AppError) as exc_info:
        limiter.check("user-1")
    assert exc_info.value.retry_after == 1

    # Exactly 86400s after t=0: first slot frees up
    clock.advance(0.2)
    limiter.check("user-1")
    assert limiter.get_usage("user-1")["daily_used"] == 30


def test_daily_resets_in_seconds_uses_ceil() -> None:
    clock = FakeClock(start=10.0)
    limiter = UserRateLimiter(max_calls=100, daily_limit=30, clock=clock)

    limiter.check("user-1")
    clock.advance(10.1)  # 86389.9s remaining
    usage = limiter.get_usage("user-1")
    assert usage["daily_used"] == 1
    assert usage["daily_resets_in_seconds"] == 86390


def test_get_usage_does_not_create_empty_entries() -> None:
    clock = FakeClock()
    limiter = UserRateLimiter(clock=clock)

    usage = limiter.get_usage("never-called")
    assert usage["rpm_used"] == 0
    assert usage["daily_used"] == 0
    assert usage["resets_in_seconds"] == 0
    assert usage["daily_resets_in_seconds"] == 0
    assert "never-called" not in limiter._hits
    assert "never-called" not in limiter._daily_hits


def test_both_limits_exhausted_reports_longer_daily_wait() -> None:
    clock = FakeClock(start=0.0)
    limiter = UserRateLimiter(max_calls=2, window_seconds=60.0, daily_limit=2, clock=clock)

    limiter.check("user-1")
    limiter.check("user-1")

    with pytest.raises(AppError) as exc_info:
        limiter.check("user-1")
    assert exc_info.value.status_code == 429
    assert "AI usage limit" in exc_info.value.message
    assert exc_info.value.retry_after == 86400


def test_concurrent_requests_cannot_exceed_limit() -> None:
    clock = FakeClock(start=0.0)
    limiter = UserRateLimiter(max_calls=100, daily_limit=30, clock=clock)
    barrier = threading.Barrier(50)
    allowed = 0
    rejected = 0
    counter_lock = threading.Lock()

    def worker() -> None:
        nonlocal allowed, rejected
        barrier.wait()
        try:
            limiter.check("shared-user")
            with counter_lock:
                allowed += 1
        except AppError as exc:
            assert exc.status_code == 429
            with counter_lock:
                rejected += 1

    threads = [threading.Thread(target=worker) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert allowed == 30
    assert rejected == 20
    assert limiter.get_usage("shared-user")["daily_used"] == 30


def test_http_429_headers_and_seed_exercise_bypass() -> None:
    clock = FakeClock(start=0.0)
    limiter = UserRateLimiter(max_calls=100, daily_limit=30, clock=clock)
    app = create_app()
    app.dependency_overrides[get_token_verifier] = FakeVerifier
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_ai_client] = FakeAI
    app.dependency_overrides[get_supabase_client] = FakeSupabase

    client = TestClient(app)
    headers = {"Authorization": "Bearer user-http"}

    for _ in range(30):
        limiter.check("user-http")

    # /v1/usage reports exact rolling reset info
    usage_resp = client.get("/v1/usage", headers=headers)
    assert usage_resp.status_code == 200
    assert usage_resp.json()["daily_used"] == 30
    assert usage_resp.json()["daily_limit"] == 30
    assert usage_resp.json()["daily_resets_in_seconds"] == 86400

    # Generated exercises are blocked with 429 + Retry-After
    blocked = client.post(
        "/v1/exercises",
        headers=headers,
        json={"source": "generated", "concept_code": "variables_and_types"},
    )
    assert blocked.status_code == 429
    assert blocked.headers.get("Retry-After") == "86400"
    assert blocked.json()["error"]["code"] == "AI_QUOTA"
    assert blocked.json()["error"]["retry_after"] == 86400

    # Curated/seed exercises bypass AI quota completely
    seed_resp = client.post(
        "/v1/exercises",
        headers=headers,
        json={"source": "seed", "concept_code": "variables_and_types"},
    )
    assert seed_resp.status_code == 200
    assert seed_resp.json()["exercise"]["source"] == "seed"

    # Direct 429 response with Retry-After header on /v1/explain
    explain_resp = client.post(
        "/v1/explain",
        headers=headers,
        json={
            "code": "x = 1",
            "file_name": "test.py",
            "start_line": 1,
        },
    )
    assert explain_resp.status_code == 429
    assert explain_resp.headers.get("Retry-After") == "86400"
    assert explain_resp.json()["error"]["code"] == "AI_QUOTA"
    assert explain_resp.json()["error"]["retry_after"] == 86400
