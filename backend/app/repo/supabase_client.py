from typing import Any

import httpx

from app.config import Settings
from app.errors import AppError

_MSG_NOT_CONFIGURED = "Exply's storage isn't set up yet. Check your local setup and try again."
_MSG_DB_UNAVAILABLE = "Couldn't save or load your data right now. Please try again in a moment."


class SupabaseClient:
    """Thin PostgREST client without an ORM.

    Uses the caller's JWT for reads where possible so RLS applies,
    and uses the secret key only for scoped backend writes.
    """

    def __init__(self, settings: Settings, timeout: float = 5.0) -> None:
        self._base_url = settings.supabase_url.rstrip("/")
        self._publishable_key = settings.supabase_publishable_key
        self._secret_key = settings.supabase_secret_key
        self._configured = settings.supabase_configured
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=self._timeout,
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
            )
        return self._client

    def _rest_url(self, table: str) -> str:
        return f"{self._base_url}/rest/v1/{table}"

    def _user_headers(self, user_token: str) -> dict[str, str]:
        return {
            "apikey": self._publishable_key,
            "Authorization": f"Bearer {user_token}",
            "Content-Type": "application/json",
        }

    def _secret_headers(self) -> dict[str, str]:
        return {
            "apikey": self._secret_key,
            "Authorization": f"Bearer {self._secret_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    async def check_reachable(self) -> bool:
        if not self._configured:
            return False
        try:
            client = self._get_client()
            response = await client.get(
                f"{self._base_url}/auth/v1/health",
                headers={"apikey": self._publishable_key},
            )
            return response.status_code < 500
        except httpx.HTTPError:
            return False

    async def get_profile(self, user_id: str, user_token: str) -> dict[str, Any] | None:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("learner_profiles"),
                headers=self._user_headers(user_token),
                params={"user_id": f"eq.{user_id}", "select": "user_id,self_level,created_at"},
            )
            response.raise_for_status()
            rows = response.json()
            return rows[0] if rows else None
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_concepts(self, user_token: str) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("concepts"),
                headers=self._user_headers(user_token),
                params={
                    "select": "code,name,sort_order,prerequisites",
                    "order": "sort_order.asc",
                },
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def upsert_profile(self, user_id: str, self_level: str = "beginner") -> dict[str, Any]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.post(
                self._rest_url("learner_profiles"),
                headers={
                    **self._secret_headers(),
                    "Prefer": "resolution=merge-duplicates,return=representation",
                },
                json={"user_id": user_id, "self_level": self_level},
            )
            response.raise_for_status()
            rows = response.json()
            return rows[0] if rows else {"user_id": user_id, "self_level": self_level}
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def create_session(
        self,
        user_id: str,
        kind: str,
        title: str,
        code_context: str | None = None,
    ) -> dict[str, Any]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.post(
                self._rest_url("sessions"),
                headers=self._secret_headers(),
                json={
                    "user_id": user_id,
                    "kind": kind,
                    "title": title[:120],
                    "code_context": code_context,
                    "stuck_count": 0,
                },
            )
            response.raise_for_status()
            rows = response.json()
            if not rows:
                raise AppError(
                    503, "DB_UNAVAILABLE", "Couldn't start a new chat. Please try again."
                )
            return dict(rows[0])
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def get_session(
        self,
        user_id: str,
        user_token: str,
        session_id: str,
    ) -> dict[str, Any] | None:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("sessions"),
                headers=self._user_headers(user_token),
                params={
                    "id": f"eq.{session_id}",
                    "user_id": f"eq.{user_id}",
                    "select": "id,kind,title,code_context,stuck_count,created_at,updated_at",
                },
            )
            response.raise_for_status()
            rows = response.json()
            return dict(rows[0]) if rows else None
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def update_session_stuck_count(
        self,
        user_id: str,
        session_id: str,
        stuck_count: int,
    ) -> None:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.patch(
                self._rest_url("sessions"),
                headers=self._secret_headers(),
                params={"id": f"eq.{session_id}", "user_id": f"eq.{user_id}"},
                json={"stuck_count": max(0, stuck_count)},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def delete_session(self, user_id: str, session_id: str) -> None:
        if not self._configured:
            return
        try:
            client = self._get_client()
            response = await client.delete(
                self._rest_url("sessions"),
                headers=self._secret_headers(),
                params={"id": f"eq.{session_id}", "user_id": f"eq.{user_id}"},
            )
            response.raise_for_status()
        except httpx.HTTPError:
            return

    async def add_message(
        self,
        user_id: str,
        session_id: str,
        role: str,
        content: dict[str, Any],
    ) -> dict[str, Any]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.post(
                self._rest_url("messages"),
                headers=self._secret_headers(),
                json={
                    "user_id": user_id,
                    "session_id": session_id,
                    "role": role,
                    "content": content,
                },
            )
            response.raise_for_status()
            rows = response.json()
            return dict(rows[0]) if rows else {}
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_messages(
        self,
        user_id: str,
        user_token: str,
        session_id: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("messages"),
                headers=self._user_headers(user_token),
                params={
                    "session_id": f"eq.{session_id}",
                    "user_id": f"eq.{user_id}",
                    "select": "id,role,content,created_at",
                    "order": "created_at.asc",
                    "limit": str(limit),
                },
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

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
        exercise_id: str | None = None,
    ) -> None:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        payload: dict[str, Any] = {
            "user_id": user_id,
            "concept_code": concept_code,
            "kind": kind,
            "success": success,
            "weight": weight,
            "hint_level": hint_level,
            "misconception_code": misconception_code,
            "source_id": source_id,
        }
        if exercise_id is not None:
            payload["exercise_id"] = exercise_id
        try:
            client = self._get_client()
            response = await client.post(
                self._rest_url("evidence"),
                headers={
                    **self._secret_headers(),
                    "Prefer": "resolution=ignore-duplicates,return=minimal",
                },
                json=payload,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_hints(
        self,
        user_id: str,
        user_token: str,
        session_id: str | None = None,
        exercise_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        params: dict[str, str] = {
            "user_id": f"eq.{user_id}",
            "select": "id,level,content,created_at",
            "order": "level.asc",
        }
        if session_id:
            params["session_id"] = f"eq.{session_id}"
        elif exercise_id:
            params["exercise_id"] = f"eq.{exercise_id}"
        else:
            return []
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("hints"),
                headers=self._user_headers(user_token),
                params=params,
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def save_hint(
        self,
        user_id: str,
        level: int,
        content: str,
        session_id: str | None = None,
        exercise_id: str | None = None,
    ) -> dict[str, Any]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.post(
                self._rest_url("hints"),
                headers=self._secret_headers(),
                json={
                    "user_id": user_id,
                    "session_id": session_id,
                    "exercise_id": exercise_id,
                    "level": level,
                    "content": content,
                },
            )
            response.raise_for_status()
            rows = response.json()
            return dict(rows[0]) if rows else {}
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_exercises(
        self,
        user_token: str,
        concept_code: str | None = None,
        exercise_type: str | None = None,
        difficulty: int | None = None,
        source: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        params: dict[str, str] = {
            "select": "id,owner_id,concept_code,type,difficulty,prompt,source,created_at",
            "order": "created_at.asc",
        }
        if concept_code:
            params["concept_code"] = f"eq.{concept_code}"
        if exercise_type:
            params["type"] = f"eq.{exercise_type}"
        if difficulty is not None:
            params["difficulty"] = f"eq.{difficulty}"
        if source:
            params["source"] = f"eq.{source}"
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("exercises"),
                headers=self._user_headers(user_token),
                params=params,
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def get_exercise(
        self,
        user_token: str,
        exercise_id: str,
    ) -> dict[str, Any] | None:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("exercises"),
                headers=self._user_headers(user_token),
                params={
                    "id": f"eq.{exercise_id}",
                    "select": (
                        "id,owner_id,concept_code,type,difficulty,prompt,source,created_at"
                    ),
                },
            )
            response.raise_for_status()
            rows = response.json()
            return dict(rows[0]) if rows else None
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def get_exercise_key(self, exercise_id: str) -> dict[str, Any] | None:
        """Read answer_key using the secret key only (never exposed to clients)."""
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("exercise_keys"),
                headers=self._secret_headers(),
                params={
                    "exercise_id": f"eq.{exercise_id}",
                    "select": "exercise_id,answer_key",
                },
            )
            response.raise_for_status()
            rows = response.json()
            return dict(rows[0]["answer_key"]) if rows else None
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def create_exercise_with_key(
        self,
        owner_id: str,
        concept_code: str,
        exercise_type: str,
        difficulty: int,
        prompt: dict[str, Any],
        answer_key: dict[str, Any],
        source: str = "generated",
    ) -> dict[str, Any]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            ex_resp = await client.post(
                self._rest_url("exercises"),
                headers=self._secret_headers(),
                json={
                    "owner_id": owner_id,
                    "concept_code": concept_code,
                    "type": exercise_type,
                    "difficulty": difficulty,
                    "prompt": prompt,
                    "source": source,
                },
            )
            ex_resp.raise_for_status()
            rows = ex_resp.json()
            if not rows:
                raise AppError(
                    503, "DB_UNAVAILABLE", "Couldn't save that exercise. Please try again."
                )
            exercise = dict(rows[0])

            key_resp = await client.post(
                self._rest_url("exercise_keys"),
                headers=self._secret_headers(),
                json={
                    "exercise_id": exercise["id"],
                    "answer_key": answer_key,
                },
            )
            key_resp.raise_for_status()
            return exercise
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def get_attempt_by_idempotency_key(
        self,
        user_id: str,
        user_token: str,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("attempts"),
                headers=self._user_headers(user_token),
                params={
                    "user_id": f"eq.{user_id}",
                    "idempotency_key": f"eq.{idempotency_key}",
                    "select": (
                        "id,exercise_id,idempotency_key,answer,correct,score,"
                        "evaluator,max_hint_level,feedback,created_at"
                    ),
                },
            )
            response.raise_for_status()
            rows = response.json()
            return dict(rows[0]) if rows else None
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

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
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.post(
                self._rest_url("attempts"),
                headers=self._secret_headers(),
                json={
                    "user_id": user_id,
                    "exercise_id": exercise_id,
                    "idempotency_key": idempotency_key,
                    "answer": answer,
                    "correct": correct,
                    "score": score,
                    "evaluator": evaluator,
                    "max_hint_level": max_hint_level,
                    "feedback": feedback,
                },
            )
            if response.status_code == 409:
                raise AppError(
                    409,
                    "CONFLICT",
                    "You already submitted this answer.",
                )
            response.raise_for_status()
            rows = response.json()
            return dict(rows[0]) if rows else {}
        except AppError:
            raise
        except httpx.HTTPStatusError as exc:
            try:
                err_code = str(exc.response.json().get("code") or "")
            except Exception:
                err_code = ""
            if exc.response.status_code == 409 or err_code == "23505":
                raise AppError(
                    409,
                    "CONFLICT",
                    "You already submitted this answer.",
                ) from exc
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_evidence(
        self,
        user_id: str,
        user_token: str,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("evidence"),
                headers=self._user_headers(user_token),
                params={
                    "user_id": f"eq.{user_id}",
                    "select": (
                        "id,concept_code,kind,success,weight,hint_level,"
                        "misconception_code,source_id,occurred_at"
                    ),
                    "order": "occurred_at.asc",
                    "limit": str(limit),
                },
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_misconception_types(
        self,
        user_token: str,
    ) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("misconception_types"),
                headers=self._user_headers(user_token),
                params={"select": "code,concept_code,description,remediation"},
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_learner_misconceptions(
        self,
        user_id: str,
        user_token: str,
    ) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("learner_misconceptions"),
                headers=self._user_headers(user_token),
                params={
                    "user_id": f"eq.{user_id}",
                    "select": "code,status,occurrences,first_seen,last_seen,disputed_at",
                },
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_concept_states(
        self,
        user_id: str,
        user_token: str,
    ) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("concept_states"),
                headers=self._user_headers(user_token),
                params={
                    "user_id": f"eq.{user_id}",
                    "select": (
                        "concept_code,status,needs_review,sufficiency,"
                        "demonstrated_at,last_evidence_at,rule_version"
                    ),
                },
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def upsert_concept_states(
        self,
        rows: list[dict[str, Any]],
    ) -> None:
        if not rows:
            return
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.post(
                self._rest_url("concept_states"),
                headers={
                    **self._secret_headers(),
                    "Prefer": "resolution=merge-duplicates,return=minimal",
                },
                json=rows,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def upsert_learner_misconceptions(
        self,
        rows: list[dict[str, Any]],
    ) -> None:
        if not rows:
            return
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.post(
                self._rest_url("learner_misconceptions"),
                headers={
                    **self._secret_headers(),
                    "Prefer": "resolution=merge-duplicates,return=minimal",
                },
                json=rows,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def dispute_misconception(
        self,
        user_id: str,
        code: str,
        disputed_at_iso: str,
    ) -> dict[str, Any] | None:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.patch(
                self._rest_url("learner_misconceptions"),
                headers=self._secret_headers(),
                params={"user_id": f"eq.{user_id}", "code": f"eq.{code}"},
                json={"status": "disputed", "disputed_at": disputed_at_iso},
            )
            response.raise_for_status()
            rows = response.json()
            return dict(rows[0]) if rows else None
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_attempts(
        self,
        user_id: str,
        user_token: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("attempts"),
                headers=self._user_headers(user_token),
                params={
                    "user_id": f"eq.{user_id}",
                    "select": (
                        "id,exercise_id,correct,score,evaluator,max_hint_level,created_at"
                    ),
                    "order": "created_at.desc",
                    "limit": str(limit),
                },
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def list_sessions(
        self,
        user_id: str,
        user_token: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.get(
                self._rest_url("sessions"),
                headers=self._user_headers(user_token),
                params={
                    "user_id": f"eq.{user_id}",
                    "select": "id,kind,title,updated_at",
                    "order": "updated_at.desc",
                    "limit": str(limit),
                },
            )
            response.raise_for_status()
            return list(response.json())
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def check_and_consume_ai_quota(
        self,
        user_id: str,
        daily_limit: int,
        rpm_limit: int,
    ) -> dict[str, Any]:
        """Atomically check and consume one AI quota slot via Postgres RPC (service_role only)."""
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.post(
                f"{self._base_url}/rest/v1/rpc/check_and_consume_ai_quota",
                headers=self._secret_headers(),
                json={
                    "p_user_id": user_id,
                    "p_daily_limit": daily_limit,
                    "p_rpm_limit": rpm_limit,
                },
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or "allowed" not in data:
                raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE)
            return data
        except AppError:
            raise
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def get_ai_usage(
        self,
        user_id: str,
        daily_limit: int,
        rpm_limit: int,
    ) -> dict[str, Any]:
        """Read rolling 24h and 60s AI usage counts via Postgres RPC (service_role only)."""
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        try:
            client = self._get_client()
            response = await client.post(
                f"{self._base_url}/rest/v1/rpc/get_ai_usage",
                headers=self._secret_headers(),
                json={
                    "p_user_id": user_id,
                    "p_daily_limit": daily_limit,
                    "p_rpm_limit": rpm_limit,
                },
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or "daily_used" not in data:
                raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE)
            return data
        except AppError:
            raise
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def delete_user_learning_data(self, user_id: str) -> None:
        """Erase all learner-owned rows in safe FK order (T-20)."""
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        deletes = [
            ("hints", {"user_id": f"eq.{user_id}"}),
            ("attempts", {"user_id": f"eq.{user_id}"}),
            ("evidence", {"user_id": f"eq.{user_id}"}),
            ("concept_states", {"user_id": f"eq.{user_id}"}),
            ("learner_misconceptions", {"user_id": f"eq.{user_id}"}),
            ("messages", {"user_id": f"eq.{user_id}"}),
            ("sessions", {"user_id": f"eq.{user_id}"}),
            ("exercises", {"owner_id": f"eq.{user_id}"}),
        ]
        try:
            client = self._get_client()
            for table, params in deletes:
                response = await client.delete(
                    self._rest_url(table),
                    headers={**self._secret_headers(), "Prefer": "return=minimal"},
                    params=params,
                )
                if response.status_code not in (200, 204, 404):
                    response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_DB_UNAVAILABLE) from exc

    async def delete_user_account(self, user_id: str) -> None:
        """Erase all learner data, profile, and Supabase Auth user account."""
        if not self._configured:
            raise AppError(503, "DB_UNAVAILABLE", _MSG_NOT_CONFIGURED)
        await self.delete_user_learning_data(user_id)
        try:
            client = self._get_client()
            prof = await client.delete(
                self._rest_url("learner_profiles"),
                headers={**self._secret_headers(), "Prefer": "return=minimal"},
                params={"user_id": f"eq.{user_id}"},
            )
            if prof.status_code not in (200, 204, 404):
                prof.raise_for_status()

            auth_del = await client.delete(
                f"{self._base_url}/auth/v1/admin/users/{user_id}",
                headers={
                    "apikey": self._secret_key,
                    "Authorization": f"Bearer {self._secret_key}",
                },
            )
            if auth_del.status_code not in (200, 204, 404):
                auth_del.raise_for_status()
        except httpx.HTTPError as exc:
            raise AppError(
                503, "DB_UNAVAILABLE", "Couldn't delete your account right now. Please try again."
            ) from exc
