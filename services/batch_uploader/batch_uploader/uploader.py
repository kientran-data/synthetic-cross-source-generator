"""Streaming CSV validator, SHA-256 calculator, and two-phase S3 batch publisher."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
from typing import Any
import uuid

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.config import Config
from botocore.exceptions import ClientError

from .config import UploaderSettings
from .contracts import DATASET_CONTRACTS, DatasetContract, FORBIDDEN_GROUND_TRUTH_COLUMNS

HASH_CHUNK_BYTES = 256 * 1024


class BatchValidationError(ValueError):
    """Raised when a source CSV violates its expected contract."""


class BatchPublishError(RuntimeError):
    """Raised when uploading or verifying a batch object fails."""


@dataclass(frozen=True)
class ValidatedCsvMetrics:
    """Verified streaming metadata computed without loading the full CSV into memory."""

    size_bytes: int
    row_count: int
    column_count: int
    sha256: str


def validate_and_measure_csv(csv_path: Path, contract: DatasetContract) -> ValidatedCsvMetrics:
    """Stream-validate CSV header/rows and compute exact raw-byte SHA-256 and file size."""
    if not csv_path.is_file():
        raise BatchValidationError(f"Source CSV not found: {csv_path.name}")

    # 1. Compute exact raw-byte SHA-256 and byte length (preserves BOM and original line endings).
    hasher = hashlib.sha256()
    size_bytes = 0
    with csv_path.open("rb") as raw_fp:
        while True:
            chunk = raw_fp.read(HASH_CHUNK_BYTES)
            if not chunk:
                break
            size_bytes += len(chunk)
            hasher.update(chunk)
    sha256_hex = hasher.hexdigest()

    if size_bytes == 0:
        raise BatchValidationError(f"Source CSV is empty: {csv_path.name}")

    # 2. Stream-validate UTF-8/UTF-8-BOM header and row widths via CSV-aware parser.
    expected_cols = list(contract.expected_columns)
    expected_width = contract.column_count
    row_count = 0
    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as text_fp:
            reader = csv.reader(text_fp)
            try:
                header = next(reader)
            except StopIteration as exc:
                raise BatchValidationError(f"Source CSV is missing a header row: {csv_path.name}") from exc

            forbidden = sorted(set(header) & FORBIDDEN_GROUND_TRUTH_COLUMNS)
            if forbidden:
                raise BatchValidationError(
                    f"Source CSV contains forbidden Ground Truth columns: {forbidden}"
                )

            if header != expected_cols:
                raise BatchValidationError(
                    f"Source CSV header does not match approved {contract.dataset} contract "
                    f"(expected {expected_width} columns, got {len(header)})"
                )

            for line_num, row in enumerate(reader, start=2):
                if len(row) != expected_width:
                    raise BatchValidationError(
                        f"Malformed CSV row at line {line_num}: expected {expected_width} columns, got {len(row)}"
                    )
                row_count += 1
    except UnicodeDecodeError as exc:
        raise BatchValidationError(f"Source CSV is not valid UTF-8: {csv_path.name}") from exc
    except csv.Error as exc:
        raise BatchValidationError(f"Malformed CSV syntax in {csv_path.name}") from exc

    return ValidatedCsvMetrics(
        size_bytes=size_bytes,
        row_count=row_count,
        column_count=expected_width,
        sha256=sha256_hex,
    )


def _object_exists(s3_client: Any, bucket: str, key: str) -> bool:
    try:
        s3_client.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code in {"404", "NoSuchKey", "NotFound"}:
            return False
        raise


def build_s3_client(settings: UploaderSettings) -> Any:
    """Create a boto3 S3 client configured with restricted uploader credentials."""
    boto_cfg = Config(
        region_name=settings.s3_region,
        connect_timeout=settings.connect_timeout,
        read_timeout=settings.read_timeout,
        retries={"max_attempts": 2, "mode": "standard"},
        s3={"addressing_style": settings.s3_addressing_style},
    )
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.access_key,
        aws_secret_access_key=settings.secret_key,
        config=boto_cfg,
    )


def publish_batch(
    settings: UploaderSettings,
    dataset: str,
    *,
    s3_client: Any | None = None,
) -> dict[str, Any]:
    """Validate source CSV, stream-upload immutable data object, verify size, then publish manifest last."""
    contract = DATASET_CONTRACTS.get(dataset)
    if contract is None:
        raise BatchValidationError(f"Unsupported dataset: {dataset}")

    csv_path = (settings.sources_dir / contract.filename).resolve()
    sources_root = settings.sources_dir.resolve()
    if sources_root not in csv_path.parents and csv_path.parent != sources_root:
        raise BatchValidationError("Resolved source CSV path escapes configured sources directory")

    metrics = validate_and_measure_csv(csv_path, contract)
    bucket = settings.bucket_for(dataset)
    batch_id = str(uuid.uuid4())
    data_key = f"batches/{batch_id}/data.csv"
    manifest_key = f"manifests/{batch_id}.json"

    client = s3_client if s3_client is not None else build_s3_client(settings)

    # Collision protection: never overwrite an existing batch or manifest.
    if _object_exists(client, bucket, data_key) or _object_exists(client, bucket, manifest_key):
        raise BatchPublishError(f"Collision detected for generated batch_id={batch_id}; aborting without overwrite")

    transfer_cfg = TransferConfig(
        multipart_threshold=settings.multipart_chunk_bytes,
        multipart_chunksize=settings.multipart_chunk_bytes,
        max_concurrency=4,
        use_threads=True,
    )

    # Phase 1: Stream exact original raw CSV bytes into immutable data object.
    with csv_path.open("rb") as raw_fp:
        client.upload_fileobj(
            raw_fp,
            bucket,
            data_key,
            ExtraArgs={"ContentType": "text/csv"},
            Config=transfer_cfg,
        )

    # Phase 2: Verify uploaded object exists with exact expected byte size before publishing manifest.
    head = client.head_object(Bucket=bucket, Key=data_key)
    uploaded_size = int(head.get("ContentLength", -1))
    if uploaded_size != metrics.size_bytes:
        raise BatchPublishError(
            f"Uploaded object size mismatch (expected {metrics.size_bytes}, got {uploaded_size}); "
            "manifest was NOT published"
        )

    # Phase 3: Publish immutable JSON manifest LAST (makes batch visible to Batch API).
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "batch_id": batch_id,
        "dataset": dataset,
        "filename": contract.filename,
        "format": "csv",
        "content_type": "text/csv",
        "size_bytes": metrics.size_bytes,
        "row_count": metrics.row_count,
        "column_count": metrics.column_count,
        "sha256": metrics.sha256,
        "created_at": created_at,
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    client.put_object(
        Bucket=bucket,
        Key=manifest_key,
        Body=io.BytesIO(manifest_bytes),
        ContentLength=len(manifest_bytes),
        ContentType="application/json",
    )

    return manifest
