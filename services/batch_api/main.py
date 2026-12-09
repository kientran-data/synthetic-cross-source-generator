"""Batch Delivery API — read-only S3 batch listing, metadata, and streaming download service."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
import logging
from typing import Any, Protocol

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse

from auth import verify_batch_bearer_token
from config import BatchApiSettings
from schemas import (
    BatchErrorResponse,
    BatchListResponse,
    BatchManifest,
    BatchSummary,
    parse_batch_list_params,
    reject_any_query_params,
    validate_batch_id,
    validate_dataset,
)
from storage import (
    BatchMetadataInconsistentError,
    BatchNotFoundError,
    BatchStorageClient,
    StorageTimeoutError,
    StorageUnavailableError,
)

LOGGER = logging.getLogger("batch_api")


class BatchStorageBackend(Protocol):
    """Minimal storage interface required by Batch API lifecycle, health, and routes."""

    def open(self) -> None: ...
    def close(self) -> None: ...
    def check_readiness(self) -> dict[str, str]: ...
    def list_batches(
        self,
        dataset: str,
        *,
        page_size: int,
        s3_continuation_token: str | None,
    ) -> tuple[list[BatchSummary], bool, str | None]: ...
    def get_batch_metadata(self, dataset: str, batch_id: str) -> BatchManifest: ...
    def open_batch_download(self, dataset: str, batch_id: str) -> tuple[BatchManifest, Any]: ...


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    LOGGER.setLevel(level)


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": {"code": code, "message": message}})


def _map_storage_exception(exc: Exception) -> JSONResponse:
    if isinstance(exc, BatchNotFoundError):
        return _error_response(404, "BATCH_NOT_FOUND", "Requested batch was not found")
    if isinstance(exc, BatchMetadataInconsistentError):
        LOGGER.error("Batch metadata consistency error (%s)", type(exc).__name__)
        return _error_response(
            503,
            "BATCH_METADATA_INCONSISTENT",
            "Published batch metadata is inconsistent with stored object",
        )
    if isinstance(exc, StorageTimeoutError):
        LOGGER.error("Object storage timeout (%s)", type(exc).__name__)
        return _error_response(503, "STORAGE_TIMEOUT", "Object storage request timed out")
    if isinstance(exc, StorageUnavailableError):
        LOGGER.error("Object storage unavailable (%s)", type(exc).__name__)
        return _error_response(503, "STORAGE_UNAVAILABLE", "Object storage is temporarily unavailable")
    LOGGER.error("Unexpected batch API error (%s)", type(exc).__name__)
    return _error_response(500, "INTERNAL_ERROR", "An unexpected internal error occurred")


def _stream_s3_body(body: Any, chunk_bytes: int) -> Iterator[bytes]:
    """Yield bounded raw CSV chunks and always close the S3 response stream in finally."""
    try:
        for chunk in body.iter_chunks(chunk_size=chunk_bytes):
            if chunk:
                yield chunk
    finally:
        try:
            body.close()
        except Exception as close_exc:
            LOGGER.warning("Error closing S3 stream body (%s)", type(close_exc).__name__)


def create_app(
    *,
    settings: BatchApiSettings | None = None,
    storage: BatchStorageBackend | None = None,
) -> FastAPI:
    """Create the Batch Delivery API FastAPI application."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        try:
            cfg = settings or BatchApiSettings.from_env()
        except ValueError as exc:
            LOGGER.error("Batch API configuration error: %s", exc)
            raise RuntimeError(f"Batch API startup failed: {exc}") from None

        _configure_logging(cfg.log_level)
        LOGGER.info("Starting Batch API with config=%s", cfg.safe_summary())

        backend: BatchStorageBackend = storage if storage is not None else BatchStorageClient(cfg)
        application.state.settings = cfg
        application.state.storage = backend

        try:
            await asyncio.to_thread(backend.open)
        except Exception as exc:
            LOGGER.error("Batch API storage client initialization failed (%s)", type(exc).__name__)
            try:
                await asyncio.to_thread(backend.close)
            except Exception:
                pass
            raise RuntimeError("Batch API startup failed") from None

        LOGGER.info("Batch API startup complete")
        try:
            yield
        finally:
            try:
                await asyncio.to_thread(backend.close)
            except Exception as close_exc:
                LOGGER.warning("Error closing Batch API storage client (%s)", type(close_exc).__name__)
            LOGGER.info("Batch API shutdown complete")

    application = FastAPI(title="Batch Delivery API", version="1.0.0", lifespan=lifespan)

    @application.exception_handler(RequestValidationError)
    async def sanitized_validation_handler(
        _request: Request,
        _exc: RequestValidationError,
    ) -> JSONResponse:
        return _error_response(422, "VALIDATION_ERROR", "Invalid request parameters")

    @application.get("/live")
    async def live() -> dict[str, str]:
        """Liveness probe; does not contact object storage."""
        return {"status": "ok", "service": "batch-api"}

    @application.get("/health")
    def health(request: Request) -> JSONResponse:
        """Readiness probe verifying storage connectivity and dataset bucket access."""
        backend: BatchStorageBackend | None = getattr(request.app.state, "storage", None)
        if backend is None:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unavailable",
                    "storage": "unavailable",
                    "buckets": {"telecom": "unavailable", "vehicle": "unavailable"},
                },
            )
        buckets = backend.check_readiness()
        all_ready = all(v == "ready" for v in buckets.values())
        return JSONResponse(
            status_code=200 if all_ready else 503,
            content={
                "status": "ok" if all_ready else "unavailable",
                "storage": "connected" if all_ready else "unavailable",
                "buckets": buckets,
            },
        )

    @application.get(
        "/api/v1/batches/{dataset}",
        response_model=BatchListResponse,
        dependencies=[Depends(verify_batch_bearer_token)],
        responses={
            401: {"model": BatchErrorResponse},
            422: {"model": BatchErrorResponse},
            500: {"model": BatchErrorResponse},
            503: {"model": BatchErrorResponse},
        },
    )
    def list_dataset_batches(dataset: str, request: Request) -> BatchListResponse | JSONResponse:
        valid_dataset = validate_dataset(dataset)
        params = parse_batch_list_params(request, valid_dataset)
        backend: BatchStorageBackend | None = getattr(request.app.state, "storage", None)
        if backend is None:
            return _error_response(503, "STORAGE_UNAVAILABLE", "Object storage is temporarily unavailable")
        try:
            items, has_next, next_token = backend.list_batches(
                valid_dataset,
                page_size=params.page_size,
                s3_continuation_token=params.s3_continuation_token,
            )
        except Exception as exc:
            return _map_storage_exception(exc)

        return BatchListResponse(
            dataset=valid_dataset,
            count=len(items),
            has_next=has_next,
            next_token=next_token,
            data=items,
        )

    @application.get(
        "/api/v1/batches/{dataset}/{batch_id}",
        response_model=BatchManifest,
        dependencies=[Depends(verify_batch_bearer_token)],
        responses={
            401: {"model": BatchErrorResponse},
            404: {"model": BatchErrorResponse},
            422: {"model": BatchErrorResponse},
            500: {"model": BatchErrorResponse},
            503: {"model": BatchErrorResponse},
        },
    )
    def get_batch_metadata(dataset: str, batch_id: str, request: Request) -> BatchManifest | JSONResponse:
        valid_dataset = validate_dataset(dataset)
        valid_batch_id = validate_batch_id(batch_id)
        reject_any_query_params(request)
        backend: BatchStorageBackend | None = getattr(request.app.state, "storage", None)
        if backend is None:
            return _error_response(503, "STORAGE_UNAVAILABLE", "Object storage is temporarily unavailable")
        try:
            return backend.get_batch_metadata(valid_dataset, valid_batch_id)
        except Exception as exc:
            return _map_storage_exception(exc)

    @application.get(
        "/api/v1/batches/{dataset}/{batch_id}/download",
        response_model=None,
        dependencies=[Depends(verify_batch_bearer_token)],
        responses={
            401: {"model": BatchErrorResponse},
            404: {"model": BatchErrorResponse},
            422: {"model": BatchErrorResponse},
            500: {"model": BatchErrorResponse},
            503: {"model": BatchErrorResponse},
        },
    )
    def download_batch_csv(dataset: str, batch_id: str, request: Request) -> StreamingResponse | JSONResponse:
        valid_dataset = validate_dataset(dataset)
        valid_batch_id = validate_batch_id(batch_id)
        reject_any_query_params(request)
        backend: BatchStorageBackend | None = getattr(request.app.state, "storage", None)
        cfg: BatchApiSettings | None = getattr(request.app.state, "settings", None)
        if backend is None or cfg is None:
            return _error_response(503, "STORAGE_UNAVAILABLE", "Object storage is temporarily unavailable")
        try:
            manifest, body = backend.open_batch_download(valid_dataset, valid_batch_id)
        except Exception as exc:
            return _map_storage_exception(exc)

        headers = {
            "Content-Disposition": f'attachment; filename="{manifest.filename}"',
            "Content-Length": str(manifest.size_bytes),
            "X-Content-SHA256": manifest.sha256,
            "Cache-Control": "no-store",
            "Content-Encoding": "identity",
        }
        return StreamingResponse(
            _stream_s3_body(body, cfg.stream_chunk_bytes),
            media_type="text/csv",
            headers=headers,
        )

    return application


app = create_app()
