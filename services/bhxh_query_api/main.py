"""BHXH Query API service (lifecycle, health, authentication, and query endpoint)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging
from typing import Any, Protocol

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from auth import verify_bearer_token
from config import Settings
from database import Database, classify_database_error, is_connection_error
from queries import execute_bhxh_query
from schemas import (
    BHXHQueryResponse,
    ErrorResponse,
    SocialInsuranceRecord,
    parse_bhxh_query_params,
)

LOGGER = logging.getLogger("bhxh_query_api")

ERROR_MESSAGES: dict[str, tuple[int, str]] = {
    "DATABASE_UNAVAILABLE": (503, "Database is temporarily unavailable"),
    "DATABASE_BUSY": (503, "Database connection pool is temporarily busy"),
    "QUERY_TIMEOUT": (503, "Database query timed out"),
    "INTERNAL_ERROR": (500, "An unexpected internal error occurred"),
}


class DatabaseBackend(Protocol):
    """Minimal database interface required by application lifecycle, health, and queries."""

    def open(self) -> None: ...
    def close(self) -> None: ...
    def check_connection(self) -> None: ...
    def check_schema_accessible(self) -> None: ...
    def read_only_repeatable_read_transaction(self) -> Any: ...


def _configure_logging(level_name: str) -> None:
    """Apply configured logging level to the service logger."""
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    LOGGER.setLevel(level)


def create_app(
    settings: Settings | None = None,
    db: DatabaseBackend | None = None,
) -> FastAPI:
    """Create and configure the BHXH Query API FastAPI application."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        try:
            cfg = settings or Settings.from_env()
        except ValueError as exc:
            LOGGER.error("BHXH Query API configuration error: %s", exc)
            raise RuntimeError(f"BHXH Query API startup failed: {exc}") from None

        _configure_logging(cfg.log_level)
        LOGGER.info("Starting BHXH Query API with config=%s", cfg.safe_summary())

        database: DatabaseBackend = db if db is not None else Database(cfg)
        application.state.settings = cfg
        application.state.db = database

        try:
            await asyncio.to_thread(database.open)
            await asyncio.to_thread(database.check_connection)
        except Exception as exc:
            LOGGER.error(
                "BHXH Query API startup failed during database initialization (%s)",
                type(exc).__name__,
            )
            try:
                await asyncio.to_thread(database.close)
            except Exception as close_exc:
                LOGGER.warning(
                    "Cleanup during startup failure encountered %s",
                    type(close_exc).__name__,
                )
            raise RuntimeError(
                "BHXH Query API startup failed during database initialization"
            ) from None

        LOGGER.info("BHXH Query API startup complete")
        try:
            yield
        finally:
            try:
                await asyncio.to_thread(database.close)
            except Exception as close_exc:
                LOGGER.warning(
                    "Error while closing database pool during shutdown (%s)",
                    type(close_exc).__name__,
                )
            LOGGER.info("BHXH Query API shutdown complete")

    application = FastAPI(
        title="BHXH Query API",
        version="1.0.0",
        lifespan=lifespan,
    )

    @application.exception_handler(RequestValidationError)
    async def sanitized_validation_error_handler(
        _request: Request,
        _exc: RequestValidationError,
    ) -> JSONResponse:
        """Return sanitized 422 response without echoing untrusted input values."""
        return JSONResponse(
            status_code=422,
            content={
                "detail": {
                    "code": "VALIDATION_ERROR",
                    "message": "Invalid request parameters",
                }
            },
        )

    @application.get("/live")
    async def live() -> dict[str, str]:
        """Liveness probe; intentionally does not query PostgreSQL."""
        return {
            "status": "ok",
            "service": "bhxh-query-api",
        }

    @application.get("/health")
    def health(request: Request) -> JSONResponse:
        """Readiness probe verifying PostgreSQL connectivity and source table access."""
        database: DatabaseBackend | None = getattr(request.app.state, "db", None)
        if database is None:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unavailable",
                    "database": "unavailable",
                    "schema": "unknown",
                },
            )

        try:
            database.check_connection()
        except Exception as exc:
            LOGGER.warning("Database connectivity check failed (%s)", type(exc).__name__)
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unavailable",
                    "database": "unavailable",
                    "schema": "unknown",
                },
            )

        try:
            database.check_schema_accessible()
        except Exception as exc:
            if is_connection_error(exc):
                LOGGER.warning(
                    "Database connection dropped during schema check (%s)",
                    type(exc).__name__,
                )
                return JSONResponse(
                    status_code=503,
                    content={
                        "status": "unavailable",
                        "database": "unavailable",
                        "schema": "unknown",
                    },
                )
            LOGGER.warning("Source schema accessibility check failed (%s)", type(exc).__name__)
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unavailable",
                    "database": "connected",
                    "schema": "unavailable",
                },
            )

        return JSONResponse(
            status_code=200,
            content={
                "status": "ok",
                "database": "connected",
                "schema": "ready",
            },
        )

    @application.get(
        "/api/v1/bhxh",
        response_model=BHXHQueryResponse,
        dependencies=[Depends(verify_bearer_token)],
        responses={
            400: {"model": ErrorResponse},
            401: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    def query_bhxh(
        request: Request,
        from_date: str | None = Query(
            default=None,
            description="Inclusive lower bound on insurance_start_date (YYYY-MM-DD).",
        ),
        to_date: str | None = Query(
            default=None,
            description="Inclusive upper bound on insurance_start_date (YYYY-MM-DD).",
        ),
        province: str | None = Query(
            default=None,
            description="Exact match filter on residence_province (max 128 chars).",
        ),
        page: str | None = Query(
            default=None,
            description="One-based page number (integer >= 1, default 1).",
        ),
        page_size: str | None = Query(
            default=None,
            description="Records per page (integer 1..100, default 50).",
        ),
    ) -> BHXHQueryResponse | JSONResponse:
        """Query synthetic social insurance records with pagination and exact filtering."""
        _ = (from_date, to_date, province, page, page_size)
        params = parse_bhxh_query_params(request)

        database: DatabaseBackend | None = getattr(request.app.state, "db", None)
        if database is None:
            status_code, message = ERROR_MESSAGES["DATABASE_UNAVAILABLE"]
            return JSONResponse(
                status_code=status_code,
                content={"detail": {"code": "DATABASE_UNAVAILABLE", "message": message}},
            )

        try:
            total_records, rows = execute_bhxh_query(
                database,
                from_date=params.from_date,
                to_date=params.to_date,
                province=params.province,
                page=params.page,
                page_size=params.page_size,
            )
            records = [SocialInsuranceRecord.model_validate(row) for row in rows]
        except Exception as exc:
            error_code = classify_database_error(exc)
            status_code, message = ERROR_MESSAGES[error_code]
            if status_code >= 500:
                LOGGER.error(
                    "BHXH query failed code=%s error_type=%s",
                    error_code,
                    type(exc).__name__,
                )
            return JSONResponse(
                status_code=status_code,
                content={"detail": {"code": error_code, "message": message}},
            )

        total_pages = (total_records + params.page_size - 1) // params.page_size
        count = len(records)
        has_next = params.page < total_pages

        return BHXHQueryResponse(
            page=params.page,
            page_size=params.page_size,
            count=count,
            total_records=total_records,
            total_pages=total_pages,
            has_next=has_next,
            data=records,
        )

    return application


app = create_app()
