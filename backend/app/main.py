import logging
import time
import uuid

from fastapi import FastAPI, Request

from app.errors import register_exception_handlers
from app.routes import (
    auth_proxy,
    debug,
    exercises,
    explain,
    health,
    hints,
    learner,
    mentor,
    profile,
    progress,
)

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("exply")


def create_app() -> FastAPI:
    app = FastAPI(title="Exply Backend", version="0.1.0")
    register_exception_handlers(app)

    @app.middleware("http")
    async def request_logging_middleware(request: Request, call_next):
        request_id = uuid.uuid4().hex[:8]
        request.state.request_id = request_id
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start) * 1000, 1)
            logger.info(
                "request_id=%s route=%s status=500 duration_ms=%s error=%s",
                request_id,
                request.url.path,
                duration_ms,
                type(exc).__name__,
            )
            raise
        duration_ms = round((time.perf_counter() - start) * 1000, 1)
        response.headers["X-Request-Id"] = request_id
        logger.info(
            "request_id=%s route=%s status=%s duration_ms=%s",
            request_id,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response

    app.include_router(health.router)
    app.include_router(auth_proxy.router)
    app.include_router(profile.router)
    app.include_router(explain.router)
    app.include_router(mentor.router)
    app.include_router(debug.router)
    app.include_router(hints.router)
    app.include_router(exercises.router)
    app.include_router(learner.router)
    app.include_router(progress.router)
    return app


app = create_app()
