"""FastAPI application. Run: uvicorn app.main:create_app --factory --env-file .env"""
import logging
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.api import admin
from app.api import documents as document_api  # noqa: F401, adds routes to admin
from app.auth import Limiter
from app.config import Settings, load_settings
from app.db import connect, migrate
from app.documents import Worker

log = logging.getLogger("saarthiai")
MAX_BODY = 64 * 1024
UPLOAD_PATH = re.compile(rf"{admin.PATH}/documents(/\d+)?")
ERROR_CODES = {
    401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
    413: "too_large", 429: "too_many_requests",
}


def setup_logging() -> None:
    """uvicorn only configures its own loggers, so without this our messages are lost."""
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)


class BodyLimit:
    """Refuse oversized request bodies, with or without a Content-Length header."""

    def __init__(self, app, max_bytes: int, upload_bytes: int):
        self.app, self.max_bytes, self.upload_bytes = app, max_bytes, upload_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        upload = scope["method"] in ("POST", "PUT") and UPLOAD_PATH.fullmatch(scope["path"])
        max_bytes = self.upload_bytes if upload else self.max_bytes
        received = 0

        async def limited():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > max_bytes:
                raise HTTPException(413, "The request is too large.")
            return message

        await self.app(scope, limited, send)


def error(status: int, code: str, message: str) -> JSONResponse:
    """The one error shape of the API. Never put internal details in message."""
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    setup_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for name in migrate(settings.database_url):
            log.info("applied migration %s", name)
        worker = Worker(settings)
        worker.start()
        yield
        worker.stop()

    app = FastAPI(
        title="SaarthiAI",
        lifespan=lifespan,
        docs_url="/api/v1/docs" if settings.enable_docs else None,
        openapi_url="/api/v1/openapi.json" if settings.enable_docs else None,
        redoc_url=None,
        # Privacy: nothing leaves the server, even if OTEL_* variables are set.
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )
    app.state.settings = settings
    app.state.limiter = Limiter()

    @app.exception_handler(HTTPException)
    def http_error(request: Request, exc: HTTPException):
        code = ERROR_CODES.get(exc.status_code, "request_failed")
        response = error(exc.status_code, code, str(exc.detail))
        response.headers.update(exc.headers or {})  # e.g. Retry-After
        return response

    @app.exception_handler(RequestValidationError)
    def invalid(request: Request, exc: RequestValidationError):
        return error(422, "invalid_request", "The request is not valid.")

    app.add_middleware(BodyLimit, max_bytes=MAX_BODY,
                       upload_bytes=settings.max_upload_mb * 1024 * 1024)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error on %s %s", request.method, request.url.path)
            response = error(500, "server_error", "Something went wrong.")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith(admin.PATH):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/v1/health")
    def health():
        try:
            with connect(settings.database_url) as conn:
                conn.execute("SELECT 1")
        except Exception:
            log.exception("health check failed")
            return error(503, "unavailable", "Service is not ready.")
        return {"status": "ok"}

    app.include_router(admin.public)
    app.include_router(admin.private)
    return app
