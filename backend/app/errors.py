from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retry_after = retry_after


def build_error_body(
    code: str,
    message: str,
    request_id: str,
    retry_after: int | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": request_id,
    }
    if retry_after is not None:
        error["retry_after"] = retry_after
    return {"error": error}


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "unknown")


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        headers: dict[str, str] = {}
        if exc.retry_after is not None:
            headers["Retry-After"] = str(exc.retry_after)
        return JSONResponse(
            status_code=exc.status_code,
            content=build_error_body(
                code=exc.code,
                message=exc.message,
                request_id=_request_id(request),
                retry_after=exc.retry_after,
            ),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc_parts = [str(part) for part in first.get("loc", [])]
        field = loc_parts[-1] if loc_parts else ""
        err_type = str(first.get("type") or "")
        ctx = first.get("ctx") or {}
        if field == "password" and err_type == "string_too_short":
            min_len = ctx.get("min_length", 6)
            detail = f"Password must be at least {min_len} characters."
        elif field == "email":
            detail = "Please enter a valid email address."
        elif field == "code" and err_type == "string_too_short":
            detail = "Select Python code first, then try again."
        else:
            detail = "Please check your input and try again."
        return JSONResponse(
            status_code=422,
            content=build_error_body(
                code="INVALID_INPUT",
                message=detail,
                request_id=_request_id(request),
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        code_map = {
            400: "BAD_REQUEST",
            401: "UNAUTHENTICATED",
            404: "NOT_FOUND",
            409: "CONFLICT",
            413: "TOO_LARGE",
            429: "RATE_LIMITED",
            503: "DB_UNAVAILABLE",
        }
        code = code_map.get(exc.status_code, "BAD_REQUEST")
        return JSONResponse(
            status_code=exc.status_code,
            content=build_error_body(
                code=code,
                message=str(exc.detail),
                request_id=_request_id(request),
            ),
        )
