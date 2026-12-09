"""NODE Gateway — central authenticated HTTP access gateway for query and batch APIs.

Routes external Bearer-authenticated requests to internal BHXH, Camera v2, and Batch API
backends, replacing external credentials with per-backend internal Bearer tokens. Holds no
database credentials, no S3 credentials, and no persistent state.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging
import os
import time
from typing import Any, Protocol

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from auth import verify_gateway_bearer_token
from config import GatewaySettings
from schemas import (
    ALLOWED_BATCH_LIST_PARAMS,
    ALLOWED_BHXH_PARAMS,
    ALLOWED_CAMERA_PARAMS,
    GatewayErrorResponse,
    extract_validated_query_params,
    gateway_error_body,
    resolve_request_id,
    validate_batch_dataset,
    validate_batch_id,
)
from upstream import ForwardResult, StreamDownloadOpenResult, UpstreamGatewayClient

LOGGER = logging.getLogger("node_gateway")


class GatewayUpstreamBackend(Protocol):
    """Minimal async interface required by the NODE Gateway application."""

    async def start(self) -> None: ...
    async def close(self) -> None: ...
    async def forward_query(
        self,
        service_name: str,
        *,
        params: list[tuple[str, str]],
        request_id: str,
    ) -> ForwardResult: ...
    async def forward_batch_list(
        self,
        dataset: str,
        *,
        params: list[tuple[str, str]],
        request_id: str,
    ) -> ForwardResult: ...
    async def forward_batch_metadata(
        self,
        dataset: str,
        batch_id: str,
        *,
        request_id: str,
    ) -> ForwardResult: ...
    async def open_batch_download_stream(
        self,
        dataset: str,
        batch_id: str,
        *,
        request_id: str,
    ) -> StreamDownloadOpenResult: ...
    async def check_backends_health(self, request_id: str) -> dict[str, str]: ...


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    LOGGER.setLevel(level)
    # Prevent httpx/httpcore from logging raw upstream URLs and query strings at INFO level.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def _build_query_router() -> APIRouter:
    """Build v1 public query router (BHXH and Camera)."""
    router = APIRouter(prefix="/api/v1", tags=["query"])

    @router.get(
        "/bhxh",
        dependencies=[Depends(verify_gateway_bearer_token)],
        responses={
            400: {"model": GatewayErrorResponse},
            401: {"model": GatewayErrorResponse},
            422: {"model": GatewayErrorResponse},
            500: {"model": GatewayErrorResponse},
            502: {"model": GatewayErrorResponse},
            503: {"model": GatewayErrorResponse},
            504: {"model": GatewayErrorResponse},
        },
    )
    async def proxy_bhxh(request: Request) -> JSONResponse:
        request.state.target_service = "bhxh"
        params = extract_validated_query_params(request, ALLOWED_BHXH_PARAMS)
        upstream: GatewayUpstreamBackend | None = getattr(request.app.state, "upstream", None)
        if upstream is None:
            request.state.error_code = "INTERNAL_ERROR"
            return JSONResponse(
                status_code=500,
                content=gateway_error_body("INTERNAL_ERROR", "Gateway upstream client is not ready"),
            )

        result = await upstream.forward_query(
            "bhxh",
            params=params,
            request_id=request.state.request_id,
        )
        request.state.error_code = result.error_code
        return JSONResponse(status_code=result.status_code, content=result.payload)

    @router.get(
        "/camera/observations",
        dependencies=[Depends(verify_gateway_bearer_token)],
        responses={
            400: {"model": GatewayErrorResponse},
            401: {"model": GatewayErrorResponse},
            422: {"model": GatewayErrorResponse},
            500: {"model": GatewayErrorResponse},
            502: {"model": GatewayErrorResponse},
            503: {"model": GatewayErrorResponse},
            504: {"model": GatewayErrorResponse},
        },
    )
    async def proxy_camera_observations(request: Request) -> JSONResponse:
        request.state.target_service = "camera"
        params = extract_validated_query_params(request, ALLOWED_CAMERA_PARAMS)
        upstream: GatewayUpstreamBackend | None = getattr(request.app.state, "upstream", None)
        if upstream is None:
            request.state.error_code = "INTERNAL_ERROR"
            return JSONResponse(
                status_code=500,
                content=gateway_error_body("INTERNAL_ERROR", "Gateway upstream client is not ready"),
            )

        result = await upstream.forward_query(
            "camera",
            params=params,
            request_id=request.state.request_id,
        )
        request.state.error_code = result.error_code
        return JSONResponse(status_code=result.status_code, content=result.payload)

    return router


def _build_batch_router() -> APIRouter:
    """Build v1 public batch delivery router (Telecom & Vehicle listing, metadata, streaming download)."""
    router = APIRouter(prefix="/api/v1/batches", tags=["batch"])

    @router.get(
        "/{dataset}",
        dependencies=[Depends(verify_gateway_bearer_token)],
        responses={
            401: {"model": GatewayErrorResponse},
            422: {"model": GatewayErrorResponse},
            500: {"model": GatewayErrorResponse},
            502: {"model": GatewayErrorResponse},
            503: {"model": GatewayErrorResponse},
            504: {"model": GatewayErrorResponse},
        },
    )
    async def proxy_list_batches(dataset: str, request: Request) -> JSONResponse:
        request.state.target_service = "batch"
        valid_dataset = validate_batch_dataset(dataset)
        params = extract_validated_query_params(request, ALLOWED_BATCH_LIST_PARAMS)
        upstream: GatewayUpstreamBackend | None = getattr(request.app.state, "upstream", None)
        if upstream is None:
            request.state.error_code = "INTERNAL_ERROR"
            return JSONResponse(
                status_code=500,
                content=gateway_error_body("INTERNAL_ERROR", "Gateway upstream client is not ready"),
            )

        result = await upstream.forward_batch_list(
            valid_dataset,
            params=params,
            request_id=request.state.request_id,
        )
        request.state.error_code = result.error_code
        return JSONResponse(status_code=result.status_code, content=result.payload)

    @router.get(
        "/{dataset}/{batch_id}",
        dependencies=[Depends(verify_gateway_bearer_token)],
        responses={
            401: {"model": GatewayErrorResponse},
            404: {"model": GatewayErrorResponse},
            422: {"model": GatewayErrorResponse},
            500: {"model": GatewayErrorResponse},
            502: {"model": GatewayErrorResponse},
            503: {"model": GatewayErrorResponse},
            504: {"model": GatewayErrorResponse},
        },
    )
    async def proxy_batch_metadata(dataset: str, batch_id: str, request: Request) -> JSONResponse:
        request.state.target_service = "batch"
        valid_dataset = validate_batch_dataset(dataset)
        valid_batch_id = validate_batch_id(batch_id)
        extract_validated_query_params(request, frozenset())
        upstream: GatewayUpstreamBackend | None = getattr(request.app.state, "upstream", None)
        if upstream is None:
            request.state.error_code = "INTERNAL_ERROR"
            return JSONResponse(
                status_code=500,
                content=gateway_error_body("INTERNAL_ERROR", "Gateway upstream client is not ready"),
            )

        result = await upstream.forward_batch_metadata(
            valid_dataset,
            valid_batch_id,
            request_id=request.state.request_id,
        )
        request.state.error_code = result.error_code
        return JSONResponse(status_code=result.status_code, content=result.payload)

    @router.get(
        "/{dataset}/{batch_id}/download",
        response_model=None,
        dependencies=[Depends(verify_gateway_bearer_token)],
        responses={
            401: {"model": GatewayErrorResponse},
            404: {"model": GatewayErrorResponse},
            422: {"model": GatewayErrorResponse},
            500: {"model": GatewayErrorResponse},
            502: {"model": GatewayErrorResponse},
            503: {"model": GatewayErrorResponse},
            504: {"model": GatewayErrorResponse},
        },
    )
    async def proxy_batch_download(
        dataset: str,
        batch_id: str,
        request: Request,
    ) -> StreamingResponse | JSONResponse:
        request.state.target_service = "batch"
        valid_dataset = validate_batch_dataset(dataset)
        valid_batch_id = validate_batch_id(batch_id)
        extract_validated_query_params(request, frozenset())
        upstream: GatewayUpstreamBackend | None = getattr(request.app.state, "upstream", None)
        if upstream is None:
            request.state.error_code = "INTERNAL_ERROR"
            return JSONResponse(
                status_code=500,
                content=gateway_error_body("INTERNAL_ERROR", "Gateway upstream client is not ready"),
            )

        opened = await upstream.open_batch_download_stream(
            valid_dataset,
            valid_batch_id,
            request_id=request.state.request_id,
        )
        if not opened.ok or opened.stream is None or opened.headers is None:
            request.state.error_code = opened.error_code or "UPSTREAM_ERROR"
            return JSONResponse(
                status_code=opened.status_code,
                content=opened.error_payload
                or gateway_error_body("UPSTREAM_ERROR", "Upstream batch download error"),
            )

        return StreamingResponse(
            opened.stream,
            media_type="text/csv",
            headers=opened.headers,
        )

    return router


def create_app(
    *,
    settings: GatewaySettings | None = None,
    upstream: GatewayUpstreamBackend | None = None,
    enable_docs: bool | None = None,
    batch_enabled: bool | None = None,
) -> FastAPI:
    """Create the NODE Gateway FastAPI application with explicit async HTTP client lifecycle."""
    if enable_docs is None:
        docs_flag = (
            settings.enable_docs
            if settings is not None
            else os.environ.get("NODE_GATEWAY_ENABLE_DOCS", "false").strip().lower() in {"true", "1", "yes"}
        )
    else:
        docs_flag = enable_docs

    if batch_enabled is None:
        mount_batch = (
            settings.batch_enabled
            if settings is not None
            else os.environ.get("NODE_BATCH_ENABLED", "false").strip().lower() in {"true", "1", "yes"}
        )
    else:
        mount_batch = batch_enabled

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        try:
            cfg = settings or GatewaySettings.from_env()
        except ValueError as exc:
            LOGGER.error("NODE Gateway configuration error: %s", exc)
            raise RuntimeError(f"NODE Gateway startup failed: {exc}") from None

        _configure_logging(cfg.log_level)
        LOGGER.info("Starting NODE Gateway with config=%s", cfg.safe_summary())

        client: GatewayUpstreamBackend = upstream if upstream is not None else UpstreamGatewayClient(cfg)
        application.state.settings = cfg
        application.state.upstream = client

        try:
            await client.start()
        except Exception as exc:
            LOGGER.error("NODE Gateway upstream client startup failed (%s)", type(exc).__name__)
            try:
                await client.close()
            except Exception:
                pass
            raise RuntimeError("NODE Gateway startup failed") from None

        LOGGER.info("NODE Gateway startup complete")
        try:
            yield
        finally:
            try:
                await client.close()
            except Exception as close_exc:
                LOGGER.warning("Error closing upstream HTTP client (%s)", type(close_exc).__name__)
            LOGGER.info("NODE Gateway shutdown complete")

    application = FastAPI(
        title="NODE Gateway",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if docs_flag else None,
        redoc_url="/redoc" if docs_flag else None,
        openapi_url="/openapi.json" if docs_flag else None,
    )

    @application.middleware("http")
    async def request_id_and_sanitized_logging(request: Request, call_next: Any) -> Any:
        request_id = resolve_request_id(request.headers.get("x-request-id"))
        request.state.request_id = request_id
        request.state.target_service = "gateway"
        request.state.error_code = None
        t0 = time.monotonic()

        try:
            response = await call_next(request)
        except Exception as exc:
            request.state.error_code = "INTERNAL_ERROR"
            response = JSONResponse(
                status_code=500,
                content=gateway_error_body("INTERNAL_ERROR", "An unexpected internal error occurred"),
            )
            LOGGER.error(
                "Unhandled gateway exception request_id=%s error_type=%s",
                request_id,
                type(exc).__name__,
            )

        duration_ms = round((time.monotonic() - t0) * 1000.0, 2)
        response.headers["X-Request-ID"] = request_id
        route = request.scope.get("route")
        route_template = getattr(route, "path", "<unmatched>")
        LOGGER.info(
            "request_id=%s method=%s route=%s status=%d duration_ms=%.2f target=%s error_code=%s",
            request_id,
            request.method,
            route_template,
            response.status_code,
            duration_ms,
            getattr(request.state, "target_service", "gateway"),
            getattr(request.state, "error_code", None) or "-",
        )
        return response

    @application.exception_handler(StarletteHTTPException)
    async def sanitized_http_exception_handler(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        if isinstance(exc.detail, dict) and "code" in exc.detail and "message" in exc.detail:
            request.state.error_code = str(exc.detail["code"])
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": {"code": str(exc.detail["code"]), "message": str(exc.detail["message"])}},
                headers=exc.headers,
            )
        if exc.status_code == 404:
            request.state.error_code = "ROUTE_NOT_FOUND"
            return JSONResponse(
                status_code=404,
                content=gateway_error_body("ROUTE_NOT_FOUND", "Requested route does not exist"),
            )
        if exc.status_code == 405:
            request.state.error_code = "METHOD_NOT_ALLOWED"
            return JSONResponse(
                status_code=405,
                content=gateway_error_body("METHOD_NOT_ALLOWED", "HTTP method is not allowed for this route"),
            )
        request.state.error_code = "INTERNAL_ERROR"
        return JSONResponse(
            status_code=500,
            content=gateway_error_body("INTERNAL_ERROR", "An unexpected internal error occurred"),
        )

    @application.exception_handler(RequestValidationError)
    async def sanitized_validation_exception_handler(
        request: Request,
        _exc: RequestValidationError,
    ) -> JSONResponse:
        request.state.error_code = "VALIDATION_ERROR"
        return JSONResponse(
            status_code=422,
            content=gateway_error_body("VALIDATION_ERROR", "Invalid request parameters"),
        )

    @application.get("/live")
    async def live() -> dict[str, str]:
        """Liveness probe; independent of backend availability."""
        return {"status": "ok", "service": "node-gateway"}

    @application.get("/health")
    async def health(request: Request) -> JSONResponse:
        """Readiness probe checking enabled query and batch backends concurrently."""
        upstream_client: GatewayUpstreamBackend | None = getattr(request.app.state, "upstream", None)
        if upstream_client is None:
            fallback = {"bhxh": "unavailable", "camera": "unavailable"}
            if mount_batch:
                fallback["batch"] = "unavailable"
            request.state.error_code = "UPSTREAM_UNAVAILABLE"
            return JSONResponse(
                status_code=503,
                content={"status": "degraded", "services": fallback},
            )

        statuses = await upstream_client.check_backends_health(request.state.request_id)
        all_ready = all(val == "ready" for val in statuses.values())
        if not all_ready:
            request.state.error_code = "UPSTREAM_UNAVAILABLE"
        return JSONResponse(
            status_code=200 if all_ready else 503,
            content={
                "status": "ok" if all_ready else "degraded",
                "services": statuses,
            },
        )

    application.include_router(_build_query_router())
    if mount_batch:
        application.include_router(_build_batch_router())
    return application


app = create_app()
