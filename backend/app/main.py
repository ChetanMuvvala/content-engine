from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import build_api_router
from app.api.routes import health as health_routes
from app.core.auth import TokenVerifier
from app.core.config import Settings, get_settings
from app.core.errors import APIError
from app.core.logging import configure_logging, request_id_var
from app.db.pool import create_pool
from app.schemas.health import ServiceInfo
from app.services.embeddings import EmbeddingService
from app.services.storage import create_storage

logger = logging.getLogger("app.request")

_HTTP_ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limited",
}


def _error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    details: object | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error: dict[str, object] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return JSONResponse(status_code=status_code, content={"error": error}, headers=headers)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.token_verifier = TokenVerifier(settings)
        pool = create_pool(settings)
        app.state.db_pool = pool
        storage = create_storage(settings)
        app.state.storage = storage
        app.state.embeddings = EmbeddingService(settings)
        if pool is not None:
            # Non-blocking open: the API still starts when the database is down,
            # and /health reports the problem.
            await pool.open()
        try:
            yield
        finally:
            if storage is not None:
                await storage.close()
            if pool is not None:
                await pool.close()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Backend API for the AI Content Engine. Phase 6: research, saved items and recreation.",
        docs_url="/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    # ------------------------------------------------------------------ errors
    @app.exception_handler(APIError)
    async def _handle_api_error(_: Request, exc: APIError) -> JSONResponse:
        return _error_response(
            exc.status_code,
            exc.code,
            exc.message,
            details=exc.details,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "loc": list(error.get("loc", [])),
                "message": error.get("msg", ""),
                "type": error.get("type", ""),
            }
            for error in exc.errors()
        ]
        return _error_response(
            422,
            "validation_error",
            "Request validation failed.",
            details=details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return _error_response(
            exc.status_code,
            _HTTP_ERROR_CODES.get(exc.status_code, "http_error"),
            message,
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(psycopg.OperationalError)
    @app.exception_handler(PoolTimeout)
    async def _handle_database_unavailable(_: Request, exc: Exception) -> JSONResponse:
        logger.warning("Database unavailable: %s", exc)
        return _error_response(
            503,
            "database_unavailable",
            "The database is temporarily unavailable.",
        )

    @app.exception_handler(psycopg.IntegrityError)
    async def _handle_integrity_error(_: Request, exc: psycopg.IntegrityError) -> JSONResponse:
        logger.warning("Database constraint violation: %s", exc)
        return _error_response(
            409,
            "constraint_violation",
            "The request conflicts with existing data.",
        )

    # --------------------------------------------------------------- middleware
    @app.middleware("http")
    async def _request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            response.headers["X-Request-ID"] = request_id
            logger.info(
                "request completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
            return response
        finally:
            request_id_var.reset(token)

    # ------------------------------------------------------------------- routes
    @app.get("/", response_model=ServiceInfo, tags=["meta"], summary="Service information")
    async def service_info() -> ServiceInfo:
        return ServiceInfo(
            name=settings.app_name,
            version=settings.app_version,
            environment=settings.environment,
            api_prefix=settings.api_prefix,
            docs_url="/docs",
            health_url="/health",
        )

    app.include_router(health_routes.router)
    app.include_router(health_routes.router, prefix=settings.api_prefix)
    app.include_router(build_api_router(), prefix=settings.api_prefix)

    return app


app = create_app()
