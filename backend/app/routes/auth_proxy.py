import re
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.auth import AuthenticatedUser, require_user
from app.config import Settings, get_settings

router = APIRouter(prefix="/v1/auth", tags=["auth"])

_ALLOWED_REDIRECT_RE = re.compile(
    r"^[a-zA-Z][a-zA-Z0-9+.-]*://exply-local\.exply/auth-callback$"
)


class EmailPasswordPayload(BaseModel):
    email: str
    password: str
    redirect_to: str | None = None


class RefreshPayload(BaseModel):
    refresh_token: str


class RecoverPayload(BaseModel):
    email: str
    redirect_to: str | None = None
    code_challenge: str | None = None
    code_challenge_method: str | None = None


class PkceExchangePayload(BaseModel):
    auth_code: str = Field(min_length=1)
    code_verifier: str = Field(min_length=1)


class UpdatePasswordPayload(BaseModel):
    password: str = Field(min_length=6)


def _forward_supabase_auth(
    settings: Settings,
    path: str,
    body: dict[str, str],
) -> Response:
    base_url = settings.supabase_url.strip().rstrip("/")
    pub_key = settings.supabase_publishable_key.strip()
    if not base_url or not pub_key:
        return Response(
            content=(
                '{"msg":"Exply\'s server setup isn\'t finished yet. '
                'Check your local setup and try again."}'
            ),
            status_code=503,
            media_type="application/json",
        )
    try:
        upstream = httpx.post(
            f"{base_url}{path}",
            headers={
                "apikey": pub_key,
                "Content-Type": "application/json",
            },
            json=body,
            timeout=15.0,
        )
    except httpx.HTTPError:
        return Response(
            content=(
                '{"msg":"Couldn\'t connect to the sign-in service. '
                'Check your internet connection and try again."}'
            ),
            status_code=502,
            media_type="application/json",
        )
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )


@router.post("/signup")
def auth_signup(
    payload: EmailPasswordPayload,
    settings: Settings = Depends(get_settings),
) -> Response:
    path = "/auth/v1/signup"
    if payload.redirect_to:
        redirect = payload.redirect_to.strip()
        if not _ALLOWED_REDIRECT_RE.match(redirect):
            return Response(
                content=(
                    '{"msg":"Couldn\'t complete that sign-in request. '
                    'Please try again from Exply."}'
                ),
                status_code=400,
                media_type="application/json",
            )
        path = f"{path}?redirect_to={quote(redirect, safe='')}"
    return _forward_supabase_auth(
        settings,
        path,
        {"email": payload.email, "password": payload.password},
    )


@router.post("/signin")
def auth_signin(
    payload: EmailPasswordPayload,
    settings: Settings = Depends(get_settings),
) -> Response:
    return _forward_supabase_auth(
        settings,
        "/auth/v1/token?grant_type=password",
        {"email": payload.email, "password": payload.password},
    )


@router.post("/refresh")
def auth_refresh(
    payload: RefreshPayload,
    settings: Settings = Depends(get_settings),
) -> Response:
    return _forward_supabase_auth(
        settings,
        "/auth/v1/token?grant_type=refresh_token",
        {"refresh_token": payload.refresh_token},
    )


@router.post("/recover")
def auth_recover(
    payload: RecoverPayload,
    settings: Settings = Depends(get_settings),
) -> Response:
    path = "/auth/v1/recover"
    if payload.redirect_to:
        redirect = payload.redirect_to.strip()
        if not _ALLOWED_REDIRECT_RE.match(redirect):
            return Response(
                content=(
                    '{"msg":"Couldn\'t complete that sign-in request. '
                    'Please try again from Exply."}'
                ),
                status_code=400,
                media_type="application/json",
            )
        path = f"{path}?redirect_to={quote(redirect, safe='')}"

    body: dict[str, str] = {"email": payload.email}
    if payload.code_challenge and payload.code_challenge_method:
        body["code_challenge"] = payload.code_challenge
        body["code_challenge_method"] = payload.code_challenge_method

    upstream = _forward_supabase_auth(settings, path, body)
    # Keep recovery responses non-enumerating for normal client responses.
    if 200 <= upstream.status_code < 300:
        return Response(
            content='{"msg":"A password reset link has been sent to your email."}',
            status_code=200,
            media_type="application/json",
        )
    return upstream


@router.post("/exchange")
def auth_pkce_exchange(
    payload: PkceExchangePayload,
    settings: Settings = Depends(get_settings),
) -> Response:
    return _forward_supabase_auth(
        settings,
        "/auth/v1/token?grant_type=pkce",
        {
            "auth_code": payload.auth_code,
            "code_verifier": payload.code_verifier,
        },
    )


@router.post("/update-password")
def auth_update_password(
    payload: UpdatePasswordPayload,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    base_url = settings.supabase_url.strip().rstrip("/")
    pub_key = settings.supabase_publishable_key.strip()
    if not base_url or not pub_key:
        return Response(
            content=(
                '{"msg":"Exply\'s server setup isn\'t finished yet. '
                'Check your local setup and try again."}'
            ),
            status_code=503,
            media_type="application/json",
        )
    try:
        upstream = httpx.put(
            f"{base_url}/auth/v1/user",
            headers={
                "apikey": pub_key,
                "Authorization": f"Bearer {user.token}",
                "Content-Type": "application/json",
            },
            json={"password": payload.password},
            timeout=15.0,
        )
    except httpx.HTTPError:
        return Response(
            content=(
                '{"msg":"Couldn\'t connect to the sign-in service. '
                'Check your internet connection and try again."}'
            ),
            status_code=502,
            media_type="application/json",
        )

    if 200 <= upstream.status_code < 300:
        return Response(
            content='{"ok":true}',
            status_code=200,
            media_type="application/json",
        )
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )
