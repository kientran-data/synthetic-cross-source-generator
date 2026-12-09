"""Paginated BHXH and Camera query consumers exporting atomic JSONL files and manifests."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
import sqlite3
import time
from typing import Any
import uuid

from .config import OutSettings
from .gateway_client import NodeGatewayClient
from .output import atomic_write_json, safe_artifact_dir, utc_now_iso

LOGGER = logging.getLogger("out_consumer.query")

BHXH_EXPECTED_COLUMNS = frozenset(
    {
        "insurance_start_date",
        "medical_facility_code",
        "initial_care_facility",
        "insurance_agency_name",
        "full_name",
        "date_of_birth",
        "gender",
        "insurance_number",
        "health_insurance_number",
        "ethnicity",
        "residence_commune",
        "residence_province",
        "residence_commune_old",
        "residence_district_old",
        "residence_province_old",
        "residence_commune_new",
        "residence_province_new",
        "residence_address_old",
        "residence_address_new",
        "identity_document_number",
        "identity_document_type",
        "nationality",
        "insurance_salary",
        "occupation",
        "employer_name",
        "employer_tax_token",
    }
)

CAMERA_EXPECTED_COLUMNS = frozenset(
    {
        "observation_id",
        "camera_id",
        "location_code",
        "camera_name",
        "road_name",
        "province_name",
        "latitude",
        "longitude",
        "observed_at",
        "detected_plate_number",
        "detected_plate_color",
        "detected_vehicle_type",
        "confidence_score",
        "speed_kph",
        "lane_number",
        "image_snapshot_path",
        "observation_direction",
        "camera_location_address",
        "camera_managing_agency",
        "source_updated_at",
        "plate_crop_image_path",
    }
)

FORBIDDEN_GROUND_TRUTH_COLUMNS = frozenset(
    {
        "person_id",
        "vehicle_id",
        "registered_owner_person_id",
        "trip_id",
        "insurance_record_id",
        "source_row_index",
    }
)

# Ephemeral SQLite-backed exact key tracker (bounded RAM, 100% exact at arbitrary scale — OUT-004).
class _DiskKeyTracker:
    """Tracks exact unique source key digests on disk so large exports never silently drop dedup."""

    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        self._conn = sqlite3.connect(str(db_path))
        self._conn.execute("PRAGMA synchronous = OFF")
        self._conn.execute("PRAGMA journal_mode = OFF")
        self._conn.execute("PRAGMA temp_store = FILE")
        self._conn.execute("CREATE TABLE seen_keys (digest BLOB PRIMARY KEY)")

    def add_or_detect_duplicate(self, digest: bytes) -> bool:
        """Insert digest; return True if unique, False if duplicate."""
        cur = self._conn.execute("INSERT OR IGNORE INTO seen_keys (digest) VALUES (?)", (digest,))
        return cur.rowcount == 1

    def close_and_unlink(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass
        if self._path.exists():
            try:
                self._path.unlink()
            except OSError:
                pass


class QueryExportError(RuntimeError):
    """Raised when paginated query retrieval encounters contract or consistency violations."""

    def __init__(self, message: str, *, error_code: str = "QUERY_EXPORT_ERROR") -> None:
        super().__init__(message)
        self.error_code = error_code


def _record_key_digest(dataset: str, row: dict[str, Any]) -> bytes:
    if dataset == "bhxh":
        key_text = f"{row['insurance_number']}\x1f{row['insurance_start_date']}\x1f{row['employer_tax_token']}"
    else:
        key_text = str(row["observation_id"])
    return hashlib.blake2b(key_text.encode("utf-8"), digest_size=16).digest()


def _export_paginated_dataset(
    client: NodeGatewayClient,
    settings: OutSettings,
    *,
    dataset: str,
    endpoint_path: str,
    filters: dict[str, str],
    expected_columns: frozenset[str],
    page_size: int = 100,
) -> tuple[dict[str, Any], Path]:
    if not filters:
        raise QueryExportError(
            f"At least one business filter is required to query {dataset}",
            error_code="FILTER_REQUIRED",
        )
    if not (1 <= page_size <= 100):
        raise QueryExportError("page_size must be between 1 and 100", error_code="VALIDATION_ERROR")

    run_id = str(uuid.uuid4())
    started_at = utc_now_iso()
    t0 = time.monotonic()

    run_dir = safe_artifact_dir(settings.data_dir, dataset, run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    final_jsonl = run_dir / "data.jsonl"
    part_jsonl = run_dir / "data.jsonl.part"
    manifest_path = run_dir / "manifest.json"

    hasher = hashlib.sha256()
    size_bytes = 0
    record_count = 0
    page_count = 0
    expected_total_records: int | None = None
    expected_total_pages: int | None = None
    key_tracker = _DiskKeyTracker(run_dir / "keys.sqlite.tmp")

    try:
        with part_jsonl.open("wb") as out_fp:
            current_page = 1
            while True:
                if current_page > settings.max_pages:
                    raise QueryExportError(
                        f"Exceeded OUT_MAX_PAGES safety limit ({settings.max_pages})",
                        error_code="MAX_PAGES_EXCEEDED",
                    )

                params = [(k, v) for k, v in filters.items()]
                params.append(("page", str(current_page)))
                params.append(("page_size", str(page_size)))

                payload = client.get_json(endpoint_path, params=params, read_timeout=settings.query_timeout)

                # Validate standardized 7-field pagination contract
                for req_key in ("page", "page_size", "count", "total_records", "total_pages", "has_next", "data"):
                    if req_key not in payload:
                        raise QueryExportError(
                            f"Missing pagination field {req_key!r} from Gateway response",
                            error_code="INVALID_RESPONSE_CONTRACT",
                        )

                if payload["page"] != current_page:
                    raise QueryExportError(
                        f"Returned page {payload['page']} does not match requested page {current_page}",
                        error_code="PAGINATION_INCONSISTENT",
                    )
                if payload["page_size"] != page_size:
                    raise QueryExportError(
                        f"Returned page_size {payload['page_size']} does not match requested {page_size}",
                        error_code="PAGINATION_INCONSISTENT",
                    )

                rows = payload["data"]
                if not isinstance(rows, list) or payload["count"] != len(rows):
                    raise QueryExportError(
                        "Response count does not match len(data)",
                        error_code="PAGINATION_INCONSISTENT",
                    )

                total_records = int(payload["total_records"])
                total_pages = int(payload["total_pages"])
                has_next = bool(payload["has_next"])

                if expected_total_records is None:
                    expected_total_records = total_records
                    expected_total_pages = total_pages
                elif total_records != expected_total_records or total_pages != expected_total_pages:
                    raise QueryExportError(
                        "Source dataset totals changed across paginated requests; aborting incomplete export",
                        error_code="SOURCE_DATA_DRIFT",
                    )

                # Validate all rows on this page BEFORE writing the page to disk
                serialized_lines: list[bytes] = []
                for row in rows:
                    if not isinstance(row, dict):
                        raise QueryExportError("Malformed record object in response", error_code="INVALID_RECORD")
                    keys = set(row.keys())
                    if not FORBIDDEN_GROUND_TRUTH_COLUMNS.isdisjoint(keys):
                        raise QueryExportError(
                            "Unexpected Ground Truth field detected in source payload",
                            error_code="GROUND_TRUTH_LEAK",
                        )
                    if keys != expected_columns:
                        raise QueryExportError(
                            f"Unexpected {dataset} record columns (expected {len(expected_columns)}, got {len(keys)})",
                            error_code="INVALID_RECORD_SCHEMA",
                        )

                    digest = _record_key_digest(dataset, row)
                    if not key_tracker.add_or_detect_duplicate(digest):
                        raise QueryExportError(
                            "Duplicate source key detected across paginated export; aborting",
                            error_code="DUPLICATE_RECORD_DETECTED",
                        )

                    line_bytes = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
                    serialized_lines.append(line_bytes)

                if record_count + len(serialized_lines) > settings.max_records:
                    raise QueryExportError(
                        f"Exceeded OUT_MAX_RECORDS safety limit ({settings.max_records})",
                        error_code="MAX_RECORDS_EXCEEDED",
                    )

                for line_bytes in serialized_lines:
                    out_fp.write(line_bytes)
                    hasher.update(line_bytes)
                    size_bytes += len(line_bytes)

                record_count += len(serialized_lines)
                page_count += 1

                if not has_next:
                    break
                current_page += 1

            out_fp.flush()

        if expected_total_records is not None and record_count != expected_total_records:
            raise QueryExportError(
                f"Retrieved record count ({record_count}) disagrees with reported total_records ({expected_total_records})",
                error_code="INCOMPLETE_EXPORT",
            )

        # Atomic finalization: rename .part -> data.jsonl, then write manifest LAST
        part_jsonl.replace(final_jsonl)

    except Exception:
        if part_jsonl.exists():
            try:
                part_jsonl.unlink()
            except OSError:
                pass
        raise
    finally:
        key_tracker.close_and_unlink()

    completed_at = utc_now_iso()
    duration_s = round(time.monotonic() - t0, 3)

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "dataset": dataset,
        "source_type": "query",
        "filters": dict(filters),
        "started_at": started_at,
        "completed_at": completed_at,
        "record_count": record_count,
        "column_count": len(expected_columns),
        "page_count": page_count,
        "size_bytes": size_bytes,
        "sha256": hasher.hexdigest(),
        "duplicate_check_exact": True,
        "status": "completed",
    }
    atomic_write_json(manifest_path, manifest)

    LOGGER.info(
        "dataset=%s run_id=%s records=%d pages=%d bytes=%d duration_s=%.3f status=completed",
        dataset,
        run_id,
        record_count,
        page_count,
        size_bytes,
        duration_s,
    )
    return manifest, run_dir


def export_bhxh_query(
    client: NodeGatewayClient,
    settings: OutSettings,
    *,
    from_date: str | None = None,
    to_date: str | None = None,
    province: str | None = None,
    page_size: int = 100,
) -> tuple[dict[str, Any], Path]:
    """Retrieve paginated BHXH records through NODE Gateway GET /api/v1/bhxh."""
    filters: dict[str, str] = {}
    if from_date:
        filters["from_date"] = from_date
    if to_date:
        filters["to_date"] = to_date
    if province:
        filters["province"] = province
    return _export_paginated_dataset(
        client,
        settings,
        dataset="bhxh",
        endpoint_path="/api/v1/bhxh",
        filters=filters,
        expected_columns=BHXH_EXPECTED_COLUMNS,
        page_size=page_size,
    )


def export_camera_query(
    client: NodeGatewayClient,
    settings: OutSettings,
    *,
    camera_id: str | None = None,
    road_name: str | None = None,
    observed_at_from: str | None = None,
    observed_at_to: str | None = None,
    page_size: int = 100,
) -> tuple[dict[str, Any], Path]:
    """Retrieve paginated Camera records through NODE Gateway GET /api/v1/camera/observations."""
    filters: dict[str, str] = {}
    if camera_id:
        filters["camera_id"] = camera_id
    if road_name:
        filters["road_name"] = road_name
    if observed_at_from:
        filters["observed_at_from"] = observed_at_from
    if observed_at_to:
        filters["observed_at_to"] = observed_at_to
    return _export_paginated_dataset(
        client,
        settings,
        dataset="camera",
        endpoint_path="/api/v1/camera/observations",
        filters=filters,
        expected_columns=CAMERA_EXPECTED_COLUMNS,
        page_size=page_size,
    )
