from dataclasses import dataclass
from typing import Protocol

import jwt
from fastapi import Depends, Header
from jwt import PyJWKClient

from app.config import Settings, get_settings
from app.errors import AppError


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    token: str


class TokenVerifier(Protocol):
    def verify(self, token: str) -> AuthenticatedUser: ...


class SupabaseJWKSVerifier:
    def __init__(self, jwks_url: str, issuer: str, audience: str = "authenticated") -> None:
        self._jwks_client = PyJWKClient(jwks_url)
        self._issuer = issuer
        self._audience = audience

    def verify(self, token: str) -> AuthenticatedUser:
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["ES256", "RS256"],
                issuer=self._issuer,
                audience=self._audience,
                options={"require": ["exp", "sub", "iss", "aud"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AppError(
                401, "UNAUTHENTICATED", "You were signed out for security. Please sign in again."
            ) from exc
        except jwt.PyJWTError as exc:
            raise AppError(
                401, "UNAUTHENTICATED", "We couldn't verify your sign-in. Please sign in again."
            ) from exc
        except Exception as exc:
            raise AppError(
                401, "UNAUTHENTICATED", "Couldn't check your sign-in right now. Please try again."
            ) from exc

        sub = payload.get("sub")
        if not isinstance(sub, str) or not sub:
            raise AppError(
                401, "UNAUTHENTICATED", "We couldn't verify your account. Please sign in again."
            )
        return AuthenticatedUser(user_id=sub, token=token)


_verifier_cache: dict[tuple[str, str], SupabaseJWKSVerifier] = {}


def get_token_verifier(settings: Settings = Depends(get_settings)) -> TokenVerifier:
    if not settings.supabase_url or "YOUR_PROJECT_REF" in settings.supabase_url:
        raise AppError(503, "DB_UNAVAILABLE", "Supabase is not configured.")
    key = (settings.jwks_url, settings.jwt_issuer)
    verifier = _verifier_cache.get(key)
    if verifier is None:
        verifier = SupabaseJWKSVerifier(jwks_url=settings.jwks_url, issuer=settings.jwt_issuer)
        _verifier_cache[key] = verifier
    return verifier


def require_user(
    authorization: str | None = Header(default=None),
    verifier: TokenVerifier = Depends(get_token_verifier),
) -> AuthenticatedUser:
    if not authorization or not authorization.startswith("Bearer "):
        raise AppError(401, "UNAUTHENTICATED", "Please sign in to use this feature.")
    token = authorization[len("Bearer ") :].strip()
    if not token:
        raise AppError(401, "UNAUTHENTICATED", "Please sign in to use this feature.")
    return verifier.verify(token)
