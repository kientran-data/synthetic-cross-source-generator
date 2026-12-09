"""Telecom and Vehicle batch listing, metadata lookup, and verified streaming downloads via NODE."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
import re
import time
from typing import Any

from .config import OutSettings
from .gateway_client import NodeGatewayClient
from .output import (
    UUID_RE,
    atomic_write_json,
    compute_file_sha256_and_size,
    safe_artifact_dir,
    utc_now_iso,
)

LOGGER = logging.getLogger("out_consumer.batch")

BATCH_DATASETS = frozenset({"telecom", "vehicle"})
EXPECTED_FILENAMES = {
    "telecom": "src_telecom_customers.csv",
    "vehicle": "src_vehicle_registrations.csv",
}
EXPECTED_COLUMNS = {"telecom": 32, "vehicle": 28}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class BatchDownloadError(RuntimeError):
    """Raised when batch metadata, cursor pagination, or SHA-256 verification fails."""

    def __init__(self, message: str, *, error_code: str = "BATCH_DOWNLOAD_ERROR") -> None:
        super().__init__(message)
        self.error_code = error_code


def _validate_dataset(dataset: str) -> str:
    if dataset not in BATCH_DATASETS:
        raise BatchDownloadError(f"Unsupported batch dataset: {dataset}", error_code="VALIDATION_ERROR")
    return dataset


def _validate_batch_id(batch_id: str) -> str:
    if not UUID_RE.fullmatch(batch_id):
        raise BatchDownloadError("batch_id must be a valid lowercase UUID", error_code="VALIDATION_ERROR")
    return batch_id


def _validate_remote_manifest(dataset: str, batch_id: str, manifest: dict[str, Any]) -> dict[str, Any]:
    required = (
        "schema_version",
        "batch_id",
        "dataset",
        "filename",
        "format",
        "content_type",
        "size_bytes",
        "row_count",
        "column_count",
        "sha256",
        "created_at",
    )
    for k in required:
        if k not in manifest:
            raise BatchDownloadError(f"Remote manifest missing required field {k!r}", error_code="INVALID_MANIFEST")
    if manifest["dataset"] != dataset or manifest["batch_id"] != batch_id:
        raise BatchDownloadError("Remote manifest identity mismatch", error_code="INVALID_MANIFEST")
    if manifest["filename"] != EXPECTED_FILENAMES[dataset]:
        raise BatchDownloadError("Remote manifest filename mismatch", error_code="INVALID_MANIFEST")
    if int(manifest["column_count"]) != EXPECTED_COLUMNS[dataset]:
        raise BatchDownloadError("Remote manifest column_count mismatch", error_code="INVALID_MANIFEST")
    if not isinstance(manifest["sha256"], str) or not SHA256_RE.fullmatch(manifest["sha256"]):
        raise BatchDownloadError("Remote manifest sha256 is invalid", error_code="INVALID_MANIFEST")
    if int(manifest["size_bytes"]) < 1 or int(manifest["row_count"]) < 0:
        raise BatchDownloadError("Remote manifest size or row count is invalid", error_code="INVALID_MANIFEST")
    return manifest


def list_batches(
    client: NodeGatewayClient,
    settings: OutSettings,
    *,
    dataset: str,
    page_size: int = 50,
    continuation_token: str | None = None,
    all_pages: bool = False,
) -> dict[str, Any]:
    """List published batches via NODE Gateway GET /api/v1/batches/{dataset} with loop protection."""
    valid_dataset = _validate_dataset(dataset)
    if not (1 <= page_size <= 100):
        raise BatchDownloadError("page_size must be between 1 and 100", error_code="VALIDATION_ERROR")

    if not all_pages:
        params: list[tuple[str, str]] = [("page_size", str(page_size))]
        if continuation_token:
            params.append(("continuation_token", continuation_token))
        return client.get_json(
            f"/api/v1/batches/{valid_dataset}",
            params=params,
            read_timeout=settings.metadata_timeout,
        )

    collected: list[dict[str, Any]] = []
    seen_cursors: set[str] = set()
    cursor = continuation_token
    pages = 0

    while True:
        pages += 1
        if pages > settings.max_pages:
            raise BatchDownloadError(
                f"Exceeded OUT_MAX_PAGES cursor limit ({settings.max_pages})",
                error_code="MAX_PAGES_EXCEEDED",
            )
        params = [("page_size", str(page_size))]
        if cursor:
            params.append(("continuation_token", cursor))
        page_resp = client.get_json(
            f"/api/v1/batches/{valid_dataset}",
            params=params,
            read_timeout=settings.metadata_timeout,
        )
        items = page_resp.get("data", [])
        if not isinstance(items, list) or page_resp.get("count") != len(items):
            raise BatchDownloadError("Invalid batch listing page envelope", error_code="INVALID_RESPONSE")
        collected.extend(items)
        has_next = bool(page_resp.get("has_next"))
        next_token = page_resp.get("next_token")
        if not has_next:
            break
        if not isinstance(next_token, str) or not next_token:
            raise BatchDownloadError("Missing next_token when has_next=true", error_code="CURSOR_ERROR")
        if next_token in seen_cursors:
            raise BatchDownloadError("Repeated continuation cursor detected; aborting loop", error_code="CURSOR_LOOP")
        seen_cursors.add(next_token)
        cursor = next_token

    return {
        "dataset": valid_dataset,
        "count": len(collected),
        "has_next": False,
        "next_token": None,
        "data": collected,
    }


def get_batch_metadata(
    client: NodeGatewayClient,
    settings: OutSettings,
    *,
    dataset: str,
    batch_id: str,
) -> dict[str, Any]:
    """Retrieve and validate batch metadata via NODE Gateway GET /api/v1/batches/{dataset}/{batch_id}."""
    valid_dataset = _validate_dataset(dataset)
    valid_batch_id = _validate_batch_id(batch_id)
    raw = client.get_json(
        f"/api/v1/batches/{valid_dataset}/{valid_batch_id}",
        read_timeout=settings.metadata_timeout,
    )
    return _validate_remote_manifest(valid_dataset, valid_batch_id, raw)


def download_batch(
    client: NodeGatewayClient,
    settings: OutSettings,
    *,
    dataset: str,
    batch_id: str,
) -> tuple[dict[str, Any], Path]:
    """Stream-download a batch CSV via NODE Gateway, verify size & SHA-256, and finalize atomically."""
    valid_dataset = _validate_dataset(dataset)
    valid_batch_id = _validate_batch_id(batch_id)
    t0 = time.monotonic()

    remote_manifest = get_batch_metadata(client, settings, dataset=valid_dataset, batch_id=valid_batch_id)
    expected_size = int(remote_manifest["size_bytes"])
    expected_sha = str(remote_manifest["sha256"])

    batch_dir = safe_artifact_dir(settings.data_dir, valid_dataset, valid_batch_id)
    final_csv = batch_dir / "data.csv"
    part_csv = batch_dir / "data.csv.part"
    manifest_path = batch_dir / "manifest.json"

    # Reuse existing completed file ONLY if size and SHA-256 match remote manifest; refuse silent overwrite!
    if final_csv.exists():
        existing_sha, existing_size = compute_file_sha256_and_size(final_csv)
        if existing_sha == expected_sha and existing_size == expected_size:
            local_manifest = {
                **remote_manifest,
                "local_filename": "data.csv",
                "verified_sha256": existing_sha,
                "verified_size_bytes": existing_size,
                "verified_at": utc_now_iso(),
                "status": "verified_reused",
            }
            atomic_write_json(manifest_path, local_manifest)
            LOGGER.info(
                "dataset=%s batch_id=%s bytes=%d status=verified_reused",
                valid_dataset,
                valid_batch_id,
                existing_size,
            )
            return local_manifest, batch_dir
        raise BatchDownloadError(
            "Existing local data.csv conflicts with remote manifest checksum/size; refusing to overwrite",
            error_code="LOCAL_FILE_CONFLICT",
        )

    batch_dir.mkdir(parents=True, exist_ok=True)
    state: dict[str, Any] = {"fp": None, "hasher": None, "received_bytes": 0}

    def _cleanup_part() -> None:
        fp = state.get("fp")
        state["fp"] = None
        if fp is not None:
            try:
                fp.close()
            except Exception:
                pass
        if part_csv.exists():
            try:
                part_csv.unlink()
            except OSError:
                pass

    def _on_open(_resp: Any) -> None:
        _cleanup_part()
        state["fp"] = part_csv.open("wb")
        state["hasher"] = hashlib.sha256()
        state["received_bytes"] = 0

    def _on_chunk(chunk: bytes) -> None:
        state["fp"].write(chunk)
        state["hasher"].update(chunk)
        state["received_bytes"] += len(chunk)

    try:
        resp_headers = client.stream_download(
            f"/api/v1/batches/{valid_dataset}/{valid_batch_id}/download",
            on_open=_on_open,
            on_chunk=_on_chunk,
            on_retry_reset=_cleanup_part,
        )
        if state["fp"] is not None:
            state["fp"].flush()
            state["fp"].close()
            state["fp"] = None

        actual_size = int(state["received_bytes"])
        actual_sha = state["hasher"].hexdigest() if state["hasher"] is not None else ""
        header_sha = resp_headers.get("x-content-sha256", "").strip()

        if actual_size != expected_size:
            raise BatchDownloadError(
                f"Downloaded byte size ({actual_size}) does not match manifest size ({expected_size})",
                error_code="SIZE_MISMATCH",
            )
        if actual_sha != expected_sha:
            raise BatchDownloadError(
                "Downloaded file SHA-256 does not match published manifest checksum",
                error_code="CHECKSUM_MISMATCH",
            )
        if header_sha and header_sha != actual_sha:
            raise BatchDownloadError(
                "Downloaded file SHA-256 does not match X-Content-SHA256 header",
                error_code="HEADER_CHECKSUM_MISMATCH",
            )

        # Atomic finalization: rename .part -> data.csv, then write local manifest LAST
        part_csv.replace(final_csv)
    except Exception:
        _cleanup_part()
        raise

    duration_s = round(time.monotonic() - t0, 3)
    local_manifest = {
        **remote_manifest,
        "local_filename": "data.csv",
        "verified_sha256": actual_sha,
        "verified_size_bytes": actual_size,
        "verified_at": utc_now_iso(),
        "status": "verified",
    }
    atomic_write_json(manifest_path, local_manifest)

    LOGGER.info(
        "dataset=%s batch_id=%s bytes=%d duration_s=%.3f status=verified",
        valid_dataset,
        valid_batch_id,
        actual_size,
        duration_s,
    )
    return local_manifest, batch_dir


def download_all_batches(
    client: NodeGatewayClient,
    settings: OutSettings,
    *,
    dataset: str,
) -> list[dict[str, Any]]:
    """List all published batches for a dataset and download each verified CSV."""
    listing = list_batches(client, settings, dataset=dataset, page_size=100, all_pages=True)
    results: list[dict[str, Any]] = []
    for item in listing["data"]:
        manifest, _ = download_batch(client, settings, dataset=dataset, batch_id=str(item["batch_id"]))
        results.append(manifest)
    return results
