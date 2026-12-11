"""Optional S3-backed HTTP Batch mode inside the single IN custom image (SERVICE_MODE=batch)."""

from __future__ import annotations

from collections.abc import Iterator
import json
import logging
import re
from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.auth import verify_bearer_token
from app.config_loader import RuntimeSettings

LOGGER = logging.getLogger("query_api.batch_mode")
BATCH_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def create_s3_client(settings: RuntimeSettings) -> Any:
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        config=BotoConfig(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=60,
            retries={"max_attempts": 2, "mode": "standard"},
        ),
    )


def _validate_batch_id(batch_id: str) -> str:
    if not BATCH_ID_RE.fullmatch(batch_id) or ".." in batch_id:
        raise HTTPException(
            status_code=422,
            detail={"code": "VALIDATION_ERROR", "message": "Invalid batch_id format"},
        )
    return batch_id


def _load_manifest(s3_client: Any, bucket: str, dataset: str, batch_id: str) -> dict[str, Any]:
    key = f"batches/{dataset}/{batch_id}/manifest.json"
    try:
        resp = s3_client.get_object(Bucket=bucket, Key=key)
        raw = resp["Body"].read(1024 * 1024)
        return json.loads(raw.decode("utf-8"))
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in {"NoSuchKey", "404", "NotFound"}:
            raise HTTPException(
                status_code=404,
                detail={"code": "BATCH_NOT_FOUND", "message": "Requested batch was not found"},
            ) from None
        LOGGER.error("S3 client error reading manifest: %s", code)
        raise HTTPException(
            status_code=503,
            detail={"code": "STORAGE_UNAVAILABLE", "message": "Object storage is temporarily unavailable"},
        ) from None
    except (BotoCoreError, json.JSONDecodeError):
        raise HTTPException(
            status_code=503,
            detail={"code": "STORAGE_UNAVAILABLE", "message": "Object storage error while reading manifest"},
        ) from None


def build_batch_router(settings: RuntimeSettings) -> APIRouter:
    router = APIRouter()
    dataset = settings.batch_dataset

    @router.get("/api/v1/batches", dependencies=[Depends(verify_bearer_token)])
    def list_batches(request: Request) -> dict[str, Any]:
        s3 = request.app.state.s3_client
        prefix = f"batches/{dataset}/"
        manifests: list[dict[str, Any]] = []
        try:
            paginator = s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=settings.s3_bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    key = obj.get("Key", "")
                    if key.endswith("/manifest.json"):
                        parts = key.split("/")
                        if len(parts) == 4:
                            manifests.append(_load_manifest(s3, settings.s3_bucket, dataset, parts[2]))
        except HTTPException:
            raise
        except (ClientError, BotoCoreError):
            raise HTTPException(
                status_code=503,
                detail={"code": "STORAGE_UNAVAILABLE", "message": "Object storage is temporarily unavailable"},
            ) from None

        manifests.sort(key=lambda m: str(m.get("created_at", "")), reverse=True)
        return {"dataset": dataset, "count": len(manifests), "batches": manifests}

    @router.get("/api/v1/batches/{batch_id}", dependencies=[Depends(verify_bearer_token)])
    def get_batch_metadata(batch_id: str, request: Request) -> dict[str, Any]:
        bid = _validate_batch_id(batch_id)
        return _load_manifest(request.app.state.s3_client, settings.s3_bucket, dataset, bid)

    @router.get("/api/v1/batches/{batch_id}/download", dependencies=[Depends(verify_bearer_token)])
    def download_batch(batch_id: str, request: Request) -> StreamingResponse:
        bid = _validate_batch_id(batch_id)
        s3 = request.app.state.s3_client
        manifest = _load_manifest(s3, settings.s3_bucket, dataset, bid)
        object_key = manifest.get("object_key")
        if not isinstance(object_key, str) or not object_key.startswith(f"batches/{dataset}/{bid}/"):
            raise HTTPException(
                status_code=500,
                detail={"code": "INTERNAL_ERROR", "message": "Invalid batch manifest object_key"},
            )
        try:
            obj = s3.get_object(Bucket=settings.s3_bucket, Key=object_key)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"NoSuchKey", "404", "NotFound"}:
                raise HTTPException(
                    status_code=404,
                    detail={"code": "BATCH_FILE_NOT_FOUND", "message": "Batch payload object not found"},
                ) from None
            raise HTTPException(
                status_code=503,
                detail={"code": "STORAGE_UNAVAILABLE", "message": "Object storage is temporarily unavailable"},
            ) from None
        except BotoCoreError:
            raise HTTPException(
                status_code=503,
                detail={"code": "STORAGE_UNAVAILABLE", "message": "Object storage is temporarily unavailable"},
            ) from None

        body = obj["Body"]
        chunk_size = settings.batch_stream_chunk_bytes

        def _stream() -> Iterator[bytes]:
            try:
                while True:
                    chunk = body.read(chunk_size)
                    if not chunk:
                        break
                    yield chunk
            finally:
                body.close()

        filename = str(manifest.get("file_name") or f"{dataset}_{bid}.csv")
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Batch-Id": bid,
            "X-Dataset": dataset,
        }
        if manifest.get("sha256"):
            headers["X-Content-SHA256"] = str(manifest["sha256"])
        if "ContentLength" in obj:
            headers["Content-Length"] = str(obj["ContentLength"])

        return StreamingResponse(
            _stream(),
            media_type=str(manifest.get("content_type") or "application/octet-stream"),
            headers=headers,
        )

    return router
