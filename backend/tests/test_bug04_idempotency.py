import asyncio
from typing import Any

import httpx
import pytest

from app.auth import AuthenticatedUser, get_token_verifier
from app.config import Settings
from app.errors import AppError
from app.main import create_app
from app.repo.supabase_client import SupabaseClient
from app.routes.explain import get_ai_client, get_rate_limiter
from app.routes.health import get_supabase_client
from app.services.teaching import UserRateLimiter


class FakeVerifier:
    def verify(self, token: str) -> AuthenticatedUser:
        return AuthenticatedUser(user_id=token or "user-1", token=token or "user-1")


class FakeAI:
    def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
        return "{}"


class AtomicAttemptSupabase:
    """In-memory fake enforcing unique (user_id, idempotency_key) like Postgres."""

    def __init__(self, race_barrier: asyncio.Event | None = None) -> None:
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
        self._precheck_count = 0
        self._race_barrier = race_barrier

    async def get_exercise(self, user_token: str, exercise_id: str) -> dict[str, Any] | None:
        return next((e for e in self.exercises if e["id"] == exercise_id), None)

    async def get_exercise_key(self, exercise_id: str) -> dict[str, Any] | None:
        return self.keys.get(exercise_id)

    async def get_attempt_by_idempotency_key(
        self,
        user_id: str,
        user_token: str,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        found = next(
            (
                a
                for a in self.attempts
                if a["user_id"] == user_id and a["idempotency_key"] == idempotency_key
            ),
            None,
        )
        # Hold the first two pre-checks together so both see existing is None,
        # reproducing the exact check-then-insert race window.
        if found is None and self._race_barrier is not None:
            self._precheck_count += 1
            if self._precheck_count >= 2:
                self._race_barrier.set()
            await asyncio.wait_for(self._race_barrier.wait(), timeout=2.0)
        return found

    async def list_hints(
        self,
        user_id: str,
        user_token: str,
        session_id: str | None = None,
        exercise_id: str | None = None,
    ) -> list[dict[str, Any]]:
        return []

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
        # Simulate Postgres unique (user_id, idempotency_key) constraint
        for existing in self.attempts:
            if (
                existing["user_id"] == user_id
                and existing["idempotency_key"] == idempotency_key
            ):
                raise AppError(
                    409,
                    "CONFLICT",
                    "Duplicate attempt for this idempotency key.",
                )
        row = {
            "id": f"att-{len(self.attempts) + 1}",
            "user_id": user_id,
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


def _build_app(db: AtomicAttemptSupabase):
    app = create_app()
    app.dependency_overrides[get_token_verifier] = FakeVerifier
    app.dependency_overrides[get_supabase_client] = lambda: db
    app.dependency_overrides[get_ai_client] = FakeAI
    app.dependency_overrides[get_rate_limiter] = lambda: UserRateLimiter(
        max_calls=100, daily_limit=30
    )
    return app


EX_ID = "10000000-0000-4000-8000-000000000101"


@pytest.mark.anyio
async def test_concurrent_attempts_same_user_same_key() -> None:
    barrier = asyncio.Event()
    db = AtomicAttemptSupabase(race_barrier=barrier)
    app = _build_app(db)
    payload = {
        "answer": "5",
        "idempotency_key": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    }

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r1, r2 = await asyncio.gather(
            client.post(
                f"/v1/exercises/{EX_ID}/attempts",
                headers={"Authorization": "Bearer user-1"},
                json=payload,
            ),
            client.post(
                f"/v1/exercises/{EX_ID}/attempts",
                headers={"Authorization": "Bearer user-1"},
                json=payload,
            ),
        )

    assert r1.status_code == 200
    assert r2.status_code == 200
    flags = sorted([r1.json()["duplicate"], r2.json()["duplicate"]])
    assert flags == [False, True]
    assert r1.json()["attempt"]["id"] == r2.json()["attempt"]["id"]
    assert len(db.attempts) == 1
    assert len(db.evidence) == 1


@pytest.mark.anyio
async def test_same_idempotency_key_different_users_are_independent() -> None:
    db = AtomicAttemptSupabase()
    app = _build_app(db)
    payload = {
        "answer": "5",
        "idempotency_key": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    }

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            f"/v1/exercises/{EX_ID}/attempts",
            headers={"Authorization": "Bearer user-a"},
            json=payload,
        )
        r2 = await client.post(
            f"/v1/exercises/{EX_ID}/attempts",
            headers={"Authorization": "Bearer user-b"},
            json=payload,
        )

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["duplicate"] is False
    assert r2.json()["duplicate"] is False
    assert r1.json()["attempt"]["id"] != r2.json()["attempt"]["id"]
    assert len(db.attempts) == 2
    assert len(db.evidence) == 2


@pytest.mark.anyio
async def test_same_user_different_idempotency_keys_create_separate_attempts() -> None:
    db = AtomicAttemptSupabase()
    app = _build_app(db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            f"/v1/exercises/{EX_ID}/attempts",
            headers={"Authorization": "Bearer user-1"},
            json={"answer": "5", "idempotency_key": "cccccccc-cccc-4ccc-8ccc-ccccccccccc1"},
        )
        r2 = await client.post(
            f"/v1/exercises/{EX_ID}/attempts",
            headers={"Authorization": "Bearer user-1"},
            json={"answer": "4", "idempotency_key": "cccccccc-cccc-4ccc-8ccc-ccccccccccc2"},
        )

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["duplicate"] is False
    assert r2.json()["duplicate"] is False
    assert r1.json()["attempt"]["correct"] is True
    assert r2.json()["attempt"]["correct"] is False
    assert len(db.attempts) == 2


@pytest.mark.anyio
async def test_save_attempt_maps_http_409_to_conflict_app_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=409,
            json={"code": "23505", "message": "duplicate key value violates unique constraint"},
        )

    settings = Settings(
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="sb_publishable_test",
        supabase_secret_key="sb_secret_test",
    )
    sb = SupabaseClient(settings)
    sb._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(AppError) as exc_info:
            await sb.save_attempt(
                user_id="user-1",
                exercise_id=EX_ID,
                idempotency_key="dddddddd-dddd-4ddd-8ddd-dddddddddddd",
                answer="5",
                correct=True,
                score=1.0,
                evaluator="exact",
                max_hint_level=0,
                feedback={"message": "Correct."},
            )
        assert exc_info.value.status_code == 409
        assert exc_info.value.code == "CONFLICT"
    finally:
        await sb._client.aclose()
