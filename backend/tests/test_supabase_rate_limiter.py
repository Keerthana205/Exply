import asyncio
import math
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.auth import AuthenticatedUser, get_token_verifier
from app.config import Settings, get_settings
from app.errors import AppError
from app.main import create_app
from app.repo.supabase_client import SupabaseClient
from app.routes.explain import get_ai_client
from app.routes.health import get_supabase_client
from app.services.teaching import SupabaseRateLimiter

MIGRATION_PATH = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "007_ai_usage_rate_limit.sql"
)


class FakeQuotaRPC:
    """Simulates the atomic Postgres RPCs with a controllable clock and per-user lock."""

    def __init__(self, start: float = 0.0, fail: bool = False) -> None:
        self.now = start
        self.fail = fail
        self._events: dict[str, list[float]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock(self, user_id: str) -> asyncio.Lock:
        if user_id not in self._locks:
            self._locks[user_id] = asyncio.Lock()
        return self._locks[user_id]

    def _prune(self, user_id: str) -> list[float]:
        rows = self._events.get(user_id, [])
        daily_cutoff = self.now - 86400.0
        kept = [t for t in rows if t > daily_cutoff]
        self._events[user_id] = kept
        return kept

    async def check_and_consume_ai_quota(
        self,
        user_id: str,
        daily_limit: int,
        rpm_limit: int,
    ) -> dict[str, Any]:
        if self.fail:
            raise AppError(503, "DB_UNAVAILABLE", "Database unreachable.")
        async with self._lock(user_id):
            rows = self._prune(user_id)
            minute_cutoff = self.now - 60.0
            minute_rows = [t for t in rows if t > minute_cutoff]
            daily_used = len(rows)
            rpm_used = len(minute_rows)
            daily_wait = (
                max(1, math.ceil((rows[0] + 86400.0) - self.now)) if rows else 0
            )
            minute_wait = (
                max(1, math.ceil((minute_rows[0] + 60.0) - self.now))
                if minute_rows
                else 0
            )

            if daily_used >= daily_limit:
                return {
                    "allowed": False,
                    "reason": "daily",
                    "rpm_used": rpm_used,
                    "rpm_limit": rpm_limit,
                    "daily_used": daily_used,
                    "daily_limit": daily_limit,
                    "resets_in_seconds": minute_wait,
                    "daily_resets_in_seconds": daily_wait,
                    "retry_after": max(
                        daily_wait, minute_wait if rpm_used >= rpm_limit else 0
                    ),
                }

            if rpm_used >= rpm_limit:
                return {
                    "allowed": False,
                    "reason": "minute",
                    "rpm_used": rpm_used,
                    "rpm_limit": rpm_limit,
                    "daily_used": daily_used,
                    "daily_limit": daily_limit,
                    "resets_in_seconds": minute_wait,
                    "daily_resets_in_seconds": daily_wait,
                    "retry_after": minute_wait,
                }

            rows.append(self.now)
            return {
                "allowed": True,
                "reason": None,
                "rpm_used": rpm_used + 1,
                "rpm_limit": rpm_limit,
                "daily_used": daily_used + 1,
                "daily_limit": daily_limit,
                "resets_in_seconds": minute_wait or 60,
                "daily_resets_in_seconds": daily_wait or 86400,
                "retry_after": 0,
            }

    async def get_ai_usage(
        self,
        user_id: str,
        daily_limit: int,
        rpm_limit: int,
    ) -> dict[str, Any]:
        if self.fail:
            raise AppError(503, "DB_UNAVAILABLE", "Database unreachable.")
        rows = self._prune(user_id)
        minute_rows = [t for t in rows if t > self.now - 60.0]
        return {
            "rpm_used": len(minute_rows),
            "rpm_limit": rpm_limit,
            "daily_used": len(rows),
            "daily_limit": daily_limit,
            "resets_in_seconds": (
                max(1, math.ceil((minute_rows[0] + 60.0) - self.now))
                if minute_rows
                else 0
            ),
            "daily_resets_in_seconds": (
                max(1, math.ceil((rows[0] + 86400.0) - self.now)) if rows else 0
            ),
        }


def test_migration_007_restricts_table_and_rpcs_to_service_role() -> None:
    sql = MIGRATION_PATH.read_text(encoding="utf-8").lower()
    assert "create table if not exists public.ai_usage_events" in sql
    assert "ai_usage_events_user_created_idx" in sql
    assert "enable row level security" in sql
    assert "revoke all on table public.ai_usage_events from public, anon, authenticated" in sql
    assert "grant select, insert, delete on table public.ai_usage_events to service_role" in sql
    assert "pg_advisory_xact_lock" in sql
    assert "security definer" in sql
    assert "set search_path = public" in sql
    assert (
        "revoke all on function public.check_and_consume_ai_quota(uuid, int, int) "
        "from public, anon, authenticated"
    ) in sql
    assert (
        "revoke all on function public.get_ai_usage(uuid, int, int) "
        "from public, anon, authenticated"
    ) in sql
    assert "grant execute on function public.check_and_consume_ai_quota" in sql
    assert "grant execute on function public.get_ai_usage" in sql


@pytest.mark.anyio
async def test_supabase_limiter_daily_minute_and_rolling_windows() -> None:
    rpc = FakeQuotaRPC(start=0.0)
    limiter = SupabaseRateLimiter(rpc, max_calls=10, daily_limit=30)

    # First 10 requests pass; 11th hits per-minute limit without consuming quota.
    for _ in range(10):
        await limiter.check_async("u1")
    with pytest.raises(AppError) as min_exc:
        await limiter.check_async("u1")
    assert min_exc.value.status_code == 429
    assert min_exc.value.code == "AI_QUOTA"
    assert min_exc.value.retry_after == 60
    assert (await limiter.get_usage_async("u1"))["daily_used"] == 10

    # Advance 60s: minute window resets, daily count stays 10.
    rpc.now = 60.0
    for _ in range(10):
        await limiter.check_async("u1")
    rpc.now = 120.0
    for _ in range(10):
        await limiter.check_async("u1")

    usage = await limiter.get_usage_async("u1")
    assert usage["daily_used"] == 30
    assert usage["daily_resets_in_seconds"] == 86280

    # 31st request hits daily limit without inserting a 31st row.
    with pytest.raises(AppError) as day_exc:
        await limiter.check_async("u1")
    assert day_exc.value.status_code == 429
    assert "AI usage limit" in day_exc.value.message
    assert day_exc.value.retry_after == 86280
    assert len(rpc._events["u1"]) == 30

    # After 86400s from first request, 10 slots from t=0 open up.
    rpc.now = 86400.0
    await limiter.check_async("u1")
    assert (await limiter.get_usage_async("u1"))["daily_used"] == 21


@pytest.mark.anyio
async def test_supabase_limiter_concurrent_requests_and_user_isolation() -> None:
    rpc = FakeQuotaRPC(start=0.0)
    limiter = SupabaseRateLimiter(rpc, max_calls=100, daily_limit=30)

    async def attempt(uid: str) -> bool:
        try:
            await limiter.check_async(uid)
            return True
        except AppError as exc:
            assert exc.status_code == 429
            return False

    results = await asyncio.gather(*[attempt("shared") for _ in range(50)])
    assert sum(results) == 30
    assert (await limiter.get_usage_async("shared"))["daily_used"] == 30

    # Different user has independent quota.
    assert await attempt("other") is True
    assert (await limiter.get_usage_async("other"))["daily_used"] == 1


@pytest.mark.anyio
async def test_supabase_limiter_fails_closed_on_db_error() -> None:
    rpc = FakeQuotaRPC(fail=True)
    ai_called = False

    class SpyAI:
        def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
            nonlocal ai_called
            ai_called = True
            return "{}"

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="sb_publishable_test",
        supabase_secret_key="sb_secret_test",
        gemini_api_key="fake-key",
    )
    app.dependency_overrides[get_token_verifier] = lambda: type(
        "V",
        (),
        {"verify": lambda self, tok: AuthenticatedUser(user_id="jwt-user", token=tok)},
    )()
    app.dependency_overrides[get_supabase_client] = lambda: rpc
    app.dependency_overrides[get_ai_client] = SpyAI

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/v1/explain",
            headers={"Authorization": "Bearer valid-tok"},
            json={"code": "x = 1", "file_name": "a.py", "start_line": 1},
        )
        usage_resp = await client.get(
            "/v1/usage", headers={"Authorization": "Bearer valid-tok"}
        )

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "DB_UNAVAILABLE"
    assert usage_resp.status_code == 503
    assert ai_called is False


@pytest.mark.anyio
async def test_supabase_client_rpc_fail_closed_on_malformed_or_http_error() -> None:
    settings = Settings(
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="sb_publishable_test",
        supabase_secret_key="sb_secret_test",
    )
    sb = SupabaseClient(settings)
    sb._client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(status_code=500, json={"message": "boom"})
        )
    )
    try:
        with pytest.raises(AppError) as exc:
            await sb.check_and_consume_ai_quota("user-1", 30, 10)
        assert exc.value.status_code == 503
        assert exc.value.code == "DB_UNAVAILABLE"
    finally:
        await sb._client.aclose()

    sb._client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(status_code=200, json={"unexpected": True})
        )
    )
    try:
        with pytest.raises(AppError) as exc2:
            await sb.check_and_consume_ai_quota("user-1", 30, 10)
        assert exc2.value.status_code == 503
    finally:
        await sb._client.aclose()
