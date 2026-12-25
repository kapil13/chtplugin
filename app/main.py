"""FastAPI application. Run: uvicorn app.main:create_app --factory --env-file .env"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.config import Settings, load_settings
from app.db import connect, migrate

log = logging.getLogger("saarthiai")


def error(status: int, code: str, message: str) -> JSONResponse:
    """The one error shape of the API. Never put internal details in message."""
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for name in migrate(settings.database_url):
            log.info("applied migration %s", name)
        yield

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

    @app.exception_handler(HTTPException)
    def http_error(request: Request, exc: HTTPException):
        codes = {404: "not_found", 405: "method_not_allowed"}
        return error(exc.status_code, codes.get(exc.status_code, "request_failed"), str(exc.detail))

    @app.exception_handler(RequestValidationError)
    def invalid(request: Request, exc: RequestValidationError):
        return error(422, "invalid_request", "The request is not valid.")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error on %s %s", request.method, request.url.path)
            response = error(500, "server_error", "Something went wrong.")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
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

    return app
