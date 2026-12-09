"""FastAPI router for Camera Query API v2 (mounted only when CAMERA_QUERY_V2_ENABLED=true)."""

from __future__ import annotations

import logging
from typing import Any, Protocol

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from v2_auth import verify_v2_bearer_token
from v2_database import classify_database_error, is_connection_error
from v2_queries import execute_camera_v2_query
from v2_schemas import (
    CameraErrorResponse,
    CameraObservationRecord,
    CameraQueryResponse,
    parse_camera_v2_query_params,
)

LOGGER = logging.getLogger("camera_query_api.v2")

V2_ERROR_MESSAGES: dict[str, tuple[int, str]] = {
    "DATABASE_UNAVAILABLE": (503, "Database is temporarily unavailable"),
    "DATABASE_BUSY": (503, "Database connection pool is temporarily busy"),
    "QUERY_TIMEOUT": (503, "Database query timed out"),
    "INTERNAL_ERROR": (500, "An unexpected internal error occurred"),
}


class CameraV2DatabaseBackend(Protocol):
    """Minimal database interface required by Camera Query API v2 lifecycle, readiness, and queries."""

    def open(self) -> None: ...
    def close(self) -> None: ...
    def check_connection(self) -> None: ...
    def check_schema_accessible(self) -> None: ...
    def read_only_repeatable_read_transaction(self) -> Any: ...


def build_v2_router() -> APIRouter:
    """Create the Camera Query API v2 router."""
    router = APIRouter(tags=["camera-v2"])

    @router.get("/api/v2/camera/health")
    def v2_health(request: Request) -> JSONResponse:
        """Readiness probe verifying v2 pool connectivity and all 21 source columns."""
        database: CameraV2DatabaseBackend | None = getattr(request.app.state, "v2_db", None)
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
            LOGGER.warning("Camera v2 connectivity check failed (%s)", type(exc).__name__)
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
                    "Camera v2 connection dropped during schema check (%s)",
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
            LOGGER.warning("Camera v2 schema accessibility check failed (%s)", type(exc).__name__)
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

    @router.get(
        "/api/v2/camera/observations",
        response_model=CameraQueryResponse,
        dependencies=[Depends(verify_v2_bearer_token)],
        responses={
            400: {"model": CameraErrorResponse},
            401: {"model": CameraErrorResponse},
            422: {"model": CameraErrorResponse},
            500: {"model": CameraErrorResponse},
            503: {"model": CameraErrorResponse},
        },
    )
    def search_observations_v2(
        request: Request,
        camera_id: str | None = Query(
            default=None,
            description="Exact match filter on camera_id (max 128 chars).",
        ),
        road_name: str | None = Query(
            default=None,
            description="Exact match filter on road_name (max 256 chars).",
        ),
        observed_at_from: str | None = Query(
            default=None,
            description="Inclusive lower bound on observed_at (YYYY-MM-DD in Asia/Ho_Chi_Minh or TZ-aware ISO-8601).",
        ),
        observed_at_to: str | None = Query(
            default=None,
            description="Upper bound on observed_at (YYYY-MM-DD inclusive local day / exclusive next-day UTC, or inclusive TZ-aware ISO-8601).",
        ),
        page: str | None = Query(
            default=None,
            description="One-based page number (integer >= 1, default 1).",
        ),
        page_size: str | None = Query(
            default=None,
            description="Records per page (integer 1..100, default 50).",
        ),
    ) -> CameraQueryResponse | JSONResponse:
        """Query camera observations with road/time filtering, pagination, and Bearer auth."""
        _ = (camera_id, road_name, observed_at_from, observed_at_to, page, page_size)
        params = parse_camera_v2_query_params(request)

        database: CameraV2DatabaseBackend | None = getattr(request.app.state, "v2_db", None)
        if database is None:
            status_code, message = V2_ERROR_MESSAGES["DATABASE_UNAVAILABLE"]
            return JSONResponse(
                status_code=status_code,
                content={"detail": {"code": "DATABASE_UNAVAILABLE", "message": message}},
            )

        try:
            total_records, rows = execute_camera_v2_query(
                database,
                camera_id=params.camera_id,
                road_name=params.road_name,
                observed_at_from=params.observed_at_from,
                observed_at_to=params.observed_at_to,
                observed_at_to_exclusive=params.observed_at_to_exclusive,
                page=params.page,
                page_size=params.page_size,
            )
            records = [CameraObservationRecord.model_validate(row) for row in rows]
        except Exception as exc:
            error_code = classify_database_error(exc)
            status_code, message = V2_ERROR_MESSAGES[error_code]
            LOGGER.error(
                "Camera v2 query failed code=%s error_type=%s",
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

        return CameraQueryResponse(
            page=params.page,
            page_size=params.page_size,
            count=count,
            total_records=total_records,
            total_pages=total_pages,
            has_next=has_next,
            data=records,
        )

    return router
