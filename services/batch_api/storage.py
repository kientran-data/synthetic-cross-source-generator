"""Shared read-only boto3 S3 storage client with manifest verification and streaming reads."""

from __future__ import annotations

import json
import logging
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, ConnectTimeoutError, ReadTimeoutError

from config import BatchApiSettings
from schemas import (
    BatchManifest,
    BatchSummary,
    UUID_RE,
    encode_continuation_token,
    validate_manifest_for_dataset,
)

LOGGER = logging.getLogger("batch_api.storage")

MANIFEST_PREFIX = "manifests/"
MAX_MANIFEST_BYTES = 64 * 1024


class BatchNotFoundError(Exception):
    """Raised when a requested published batch manifest does not exist."""


class BatchMetadataInconsistentError(Exception):
    """Raised when a published manifest is corrupt or disagrees with the stored CSV object."""


class StorageTimeoutError(Exception):
    """Raised when S3 storage exceeds connect or read timeout."""


class StorageUnavailableError(Exception):
    """Raised when S3 storage is unreachable or returns an unexpected storage failure."""


def _is_not_found(exc: ClientError) -> bool:
    code = str(exc.response.get("Error", {}).get("Code", ""))
    http_status = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) or 0)
    return code in {"404", "NoSuchKey", "NotFound"} or http_status == 404


def _translate_boto_error(exc: Exception) -> Exception:
    if isinstance(exc, (ConnectTimeoutError, ReadTimeoutError)):
        return StorageTimeoutError("Object storage request timed out")
    if isinstance(exc, ClientError):
        if _is_not_found(exc):
            return BatchNotFoundError("Requested batch was not found")
        return StorageUnavailableError("Object storage request failed")
    if isinstance(exc, BotoCoreError):
        return StorageUnavailableError("Object storage is unavailable")
    return exc


class BatchStorageClient:
    """Manages one shared read-only boto3 S3 client for Batch API."""

    def __init__(self, settings: BatchApiSettings) -> None:
        self._settings = settings
        self._client: Any | None = None

    def open(self) -> None:
        if self._client is not None:
            return
        boto_cfg = Config(
            region_name=self._settings.s3_region,
            connect_timeout=self._settings.s3_connect_timeout,
            read_timeout=self._settings.s3_read_timeout,
            max_pool_connections=self._settings.s3_max_pool_connections,
            retries={"max_attempts": 1},
            s3={"addressing_style": self._settings.s3_addressing_style},
        )
        self._client = boto3.client(
            "s3",
            endpoint_url=self._settings.s3_endpoint_url,
            aws_access_key_id=self._settings.s3_access_key,
            aws_secret_access_key=self._settings.s3_secret_key,
            config=boto_cfg,
        )

    def close(self) -> None:
        client = self._client
        self._client = None
        if client is not None and hasattr(client, "close"):
            client.close()

    def _require_client(self) -> Any:
        if self._client is None:
            raise StorageUnavailableError("Object storage client is not open")
        return self._client

    def check_readiness(self) -> dict[str, str]:
        """Verify both dataset buckets are accessible with bounded MaxKeys=1 listing."""
        client = self._require_client()
        statuses: dict[str, str] = {}
        for dataset in ("telecom", "vehicle"):
            bucket = self._settings.bucket_for(dataset)
            try:
                client.list_objects_v2(Bucket=bucket, Prefix=MANIFEST_PREFIX, MaxKeys=1)
                statuses[dataset] = "ready"
            except Exception as exc:
                LOGGER.warning("Bucket readiness check failed dataset=%s error_type=%s", dataset, type(exc).__name__)
                statuses[dataset] = "unavailable"
        return statuses

    def _read_manifest_by_key(
        self,
        bucket: str,
        manifest_key: str,
        *,
        expected_dataset: str,
        expected_batch_id: str | None = None,
    ) -> BatchManifest:
        client = self._require_client()
        try:
            obj = client.get_object(Bucket=bucket, Key=manifest_key)
        except Exception as exc:
            raise _translate_boto_error(exc) from None

        body = obj["Body"]
        try:
            raw = body.read(MAX_MANIFEST_BYTES + 1)
        finally:
            body.close()

        if len(raw) > MAX_MANIFEST_BYTES:
            raise BatchMetadataInconsistentError("Published batch manifest exceeds allowed size")

        try:
            parsed = json.loads(raw.decode("utf-8"))
            return validate_manifest_for_dataset(
                parsed,
                expected_dataset=expected_dataset,
                expected_batch_id=expected_batch_id,
            )
        except Exception:
            raise BatchMetadataInconsistentError("Published batch manifest is invalid") from None

    def list_batches(
        self,
        dataset: str,
        *,
        page_size: int,
        s3_continuation_token: str | None,
    ) -> tuple[list[BatchSummary], bool, str | None]:
        """List one bounded page of published manifests for the selected dataset."""
        client = self._require_client()
        bucket = self._settings.bucket_for(dataset)
        kwargs: dict[str, Any] = {
            "Bucket": bucket,
            "Prefix": MANIFEST_PREFIX,
            "MaxKeys": page_size,
        }
        if s3_continuation_token is not None:
            kwargs["ContinuationToken"] = s3_continuation_token

        try:
            resp = client.list_objects_v2(**kwargs)
        except Exception as exc:
            raise _translate_boto_error(exc) from None

        summaries: list[BatchSummary] = []
        for entry in resp.get("Contents", []):
            key = str(entry.get("Key", ""))
            if not key.startswith(MANIFEST_PREFIX) or not key.endswith(".json"):
                continue
            stem = key[len(MANIFEST_PREFIX) : -len(".json")]
            if not UUID_RE.fullmatch(stem):
                continue
            manifest = self._read_manifest_by_key(
                bucket,
                key,
                expected_dataset=dataset,
                expected_batch_id=stem,
            )
            summaries.append(
                BatchSummary(
                    batch_id=manifest.batch_id,
                    filename=manifest.filename,
                    format=manifest.format,
                    size_bytes=manifest.size_bytes,
                    row_count=manifest.row_count,
                    column_count=manifest.column_count,
                    sha256=manifest.sha256,
                    created_at=manifest.created_at,
                )
            )

        is_truncated = bool(resp.get("IsTruncated", False))
        next_s3_token = resp.get("NextContinuationToken") if is_truncated else None
        opaque_next = encode_continuation_token(dataset, str(next_s3_token)) if next_s3_token else None
        return summaries, is_truncated, opaque_next

    def get_batch_metadata(self, dataset: str, batch_id: str) -> BatchManifest:
        """Load manifest and verify the referenced CSV object exists with matching byte size."""
        client = self._require_client()
        bucket = self._settings.bucket_for(dataset)
        manifest_key = f"{MANIFEST_PREFIX}{batch_id}.json"
        data_key = f"batches/{batch_id}/data.csv"

        manifest = self._read_manifest_by_key(
            bucket,
            manifest_key,
            expected_dataset=dataset,
            expected_batch_id=batch_id,
        )

        try:
            head = client.head_object(Bucket=bucket, Key=data_key)
        except ClientError as exc:
            if _is_not_found(exc):
                raise BatchMetadataInconsistentError("Published batch object is missing") from None
            raise _translate_boto_error(exc) from None
        except Exception as exc:
            raise _translate_boto_error(exc) from None

        actual_size = int(head.get("ContentLength", -1))
        if actual_size != manifest.size_bytes:
            raise BatchMetadataInconsistentError("Published batch object size disagrees with manifest")

        return manifest

    def open_batch_download(self, dataset: str, batch_id: str) -> tuple[BatchManifest, Any]:
        """Validate manifest and open streaming S3 body handle verified against expected size."""
        client = self._require_client()
        bucket = self._settings.bucket_for(dataset)
        manifest_key = f"{MANIFEST_PREFIX}{batch_id}.json"
        data_key = f"batches/{batch_id}/data.csv"

        manifest = self._read_manifest_by_key(
            bucket,
            manifest_key,
            expected_dataset=dataset,
            expected_batch_id=batch_id,
        )

        try:
            obj = client.get_object(Bucket=bucket, Key=data_key)
        except ClientError as exc:
            if _is_not_found(exc):
                raise BatchMetadataInconsistentError("Published batch object is missing") from None
            raise _translate_boto_error(exc) from None
        except Exception as exc:
            raise _translate_boto_error(exc) from None

        body = obj["Body"]
        actual_size = int(obj.get("ContentLength", -1))
        if actual_size != manifest.size_bytes:
            try:
                body.close()
            except Exception:
                pass
            raise BatchMetadataInconsistentError("Published batch object size disagrees with manifest")

        return manifest, body
