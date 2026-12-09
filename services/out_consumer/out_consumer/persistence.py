"""Optional independent OUT PostgreSQL schema initialization and transactional persistence.

Used ONLY when OUT_PERSISTENCE_ENABLED=true. Connects exclusively to the receiver OUT database
(OUT_DB_*), never to the Source System PostgreSQL database.
"""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import logging
from pathlib import Path
from typing import Any
import uuid

import psycopg
from psycopg.rows import dict_row

from .config import OutDatabaseSettings, OutSettings
from .output import compute_file_sha256_and_size, safe_artifact_dir, utc_now_iso

LOGGER = logging.getLogger("out_consumer.persistence")

VN_TZ = timezone(timedelta(hours=7))

OUT_INIT_SQL_FILES: tuple[str, ...] = (
    "001_bhxh.sql",
    "002_camera.sql",
    "003_telecom.sql",
    "004_vehicle.sql",
    "005_processing_metadata.sql",
)

BHXH_COLS: tuple[str, ...] = (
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
)

CAMERA_COLS: tuple[str, ...] = (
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
)

TELECOM_COLS: tuple[str, ...] = (
    "msisdn",
    "telco_operator",
    "identity_document_number",
    "document_issue_date",
    "document_issue_place",
    "document_expiry_date",
    "residence_address",
    "customer_id",
    "full_name",
    "date_of_birth",
    "gender",
    "nationality",
    "contract_id",
    "sub_id",
    "email",
    "sim_serial",
    "imsi",
    "plan_code",
    "sim_activated_at",
    "plan_type",
    "interests",
    "occupation",
    "billing_address",
    "residence_commune",
    "residence_province",
    "residence_commune_old",
    "residence_district_old",
    "residence_province_old",
    "residence_commune_new",
    "residence_province_new",
    "residence_address_old",
    "residence_address_new",
)

VEHICLE_COLS: tuple[str, ...] = (
    "plate_number",
    "plate_color",
    "vehicle_color",
    "owner_document_number",
    "owner_document_issue_date",
    "owner_document_issue_place",
    "registered_owner_name",
    "registered_owner_dob",
    "registered_owner_gender",
    "plate_registration_date",
    "registration_fee_payment_place",
    "owner_address",
    "residence_commune_old",
    "residence_district_old",
    "residence_province_old",
    "residence_commune_new",
    "residence_province_new",
    "residence_address_old",
    "residence_address_new",
    "created_at",
    "source_updated_at",
    "contact_phone",
    "contact_email",
    "vehicle_type",
    "manufacture_year",
    "vehicle_model",
    "vin_token",
    "engine_token",
)

REQUIRED_OUT_TABLES: dict[str, set[str]] = {
    "out_social_insurance": set(BHXH_COLS) | {"out_source_run_id", "out_received_at"},
    "out_camera_observations": set(CAMERA_COLS) | {"out_source_run_id", "out_received_at"},
    "out_telecom_customers": set(TELECOM_COLS) | {"batch_id", "out_received_at"},
    "out_vehicle_registrations": set(VEHICLE_COLS) | {"batch_id", "out_received_at"},
    "out_processing_runs": {
        "run_id",
        "dataset",
        "source_type",
        "started_at",
        "completed_at",
        "record_count",
        "inserted_count",
        "skipped_count",
        "status",
        "error_code",
    },
    "out_processed_batches": {"dataset", "batch_id", "sha256", "size_bytes", "row_count", "processed_at"},
}


class PersistenceError(RuntimeError):
    """Sanitized OUT database persistence or conflict error."""

    def __init__(self, message: str, *, error_code: str = "PERSISTENCE_ERROR") -> None:
        super().__init__(message)
        self.error_code = error_code


def _parse_iso_utc(raw: str) -> datetime:
    text = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise PersistenceError("Expected timezone-aware ISO timestamp", error_code="INVALID_TIMESTAMP")
    return dt.astimezone(timezone.utc)


def _parse_vn_csv_datetime(raw: str) -> datetime:
    text = raw.strip()
    try:
        return datetime.strptime(text, "%d-%m-%Y %H:%M:%S").replace(tzinfo=VN_TZ)
    except ValueError as exc:
        raise PersistenceError("Invalid source CSV datetime format (expected DD-MM-YYYY HH:MM:SS)") from exc


def _parse_optional_iso_date(raw: str) -> date | None:
    text = raw.strip()
    if not text:
        return None
    return date.fromisoformat(text)


def _connect_out_db(db_settings: OutDatabaseSettings, *, autocommit: bool = False) -> psycopg.Connection[Any]:
    kwargs = db_settings.psycopg_connect_kwargs()
    kwargs["autocommit"] = autocommit
    kwargs["row_factory"] = dict_row
    return psycopg.connect(**kwargs)


def validate_out_schema(conn: psycopg.Connection[Any]) -> None:
    """Verify all required OUT receiver tables and columns exist with compatible structure."""
    with conn.cursor() as cur:
        for table_name, expected_cols in REQUIRED_OUT_TABLES.items():
            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = %s
                """,
                (table_name,),
            )
            actual_cols = {row["column_name"] for row in cur.fetchall()}
            if not actual_cols:
                raise PersistenceError(
                    f"Required OUT receiver table missing: public.{table_name}",
                    error_code="OUT_SCHEMA_MISSING",
                )
            missing = sorted(expected_cols - actual_cols)
            if missing:
                raise PersistenceError(
                    f"Incompatible OUT schema on public.{table_name}; missing columns: {missing}",
                    error_code="OUT_SCHEMA_MISMATCH",
                )


def initialize_out_schema(db_settings: OutDatabaseSettings) -> None:
    """Idempotently initialize and validate independent OUT PostgreSQL tables (never drops/truncates)."""
    sql_root = db_settings.sql_dir.resolve()
    conn = _connect_out_db(db_settings, autocommit=True)
    try:
        for filename in OUT_INIT_SQL_FILES:
            script_path = (sql_root / filename).resolve()
            if sql_root not in script_path.parents or not script_path.is_file():
                raise PersistenceError(f"OUT init SQL artifact missing: {filename}", error_code="OUT_SQL_MISSING")
            sql_text = script_path.read_text(encoding="utf-8-sig")
            with conn.cursor() as cur:
                cur.execute(sql_text)
        validate_out_schema(conn)
        LOGGER.info("Initialized and validated OUT PostgreSQL schema (%d artifacts)", len(OUT_INIT_SQL_FILES))
    finally:
        conn.close()


def _load_and_verify_artifact(
    settings: OutSettings,
    *,
    dataset: str,
    artifact_id: str,
    expected_filename: str,
) -> tuple[dict[str, Any], Path]:
    artifact_dir = safe_artifact_dir(settings.data_dir, dataset, artifact_id)
    data_path = artifact_dir / expected_filename
    manifest_path = artifact_dir / "manifest.json"
    if not data_path.is_file() or not manifest_path.is_file():
        raise PersistenceError(
            f"Completed local artifact not found for dataset={dataset} id={artifact_id}",
            error_code="ARTIFACT_NOT_FOUND",
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("dataset") != dataset:
        raise PersistenceError("Local manifest dataset mismatch", error_code="INVALID_MANIFEST")

    actual_sha, actual_size = compute_file_sha256_and_size(data_path)
    expected_sha = str(manifest.get("verified_sha256") or manifest.get("sha256") or "")
    expected_size = int(manifest.get("verified_size_bytes") or manifest.get("size_bytes") or -1)
    if actual_sha != expected_sha or actual_size != expected_size:
        raise PersistenceError(
            "Local artifact checksum or byte size failed re-verification before DB import",
            error_code="ARTIFACT_INTEGRITY_FAILED",
        )
    return manifest, data_path


def _normalize_bhxh_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["insurance_start_date"] = date.fromisoformat(str(row["insurance_start_date"]))
    out["date_of_birth"] = date.fromisoformat(str(row["date_of_birth"]))
    out["insurance_salary"] = Decimal(str(row["insurance_salary"])).quantize(Decimal("0.01"))
    return out


def _normalize_camera_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["latitude"] = float(row["latitude"])
    out["longitude"] = float(row["longitude"])
    out["confidence_score"] = float(row["confidence_score"])
    out["speed_kph"] = float(row["speed_kph"])
    out["lane_number"] = int(row["lane_number"])
    out["observed_at"] = _parse_iso_utc(str(row["observed_at"]))
    out["source_updated_at"] = _parse_iso_utc(str(row["source_updated_at"]))
    return out


def persist_query_export(settings: OutSettings, *, dataset: str, run_id: str) -> dict[str, Any]:
    """Transactionally import a verified BHXH or Camera JSONL export into OUT PostgreSQL."""
    if not settings.persistence_enabled or settings.db is None:
        raise PersistenceError("OUT_PERSISTENCE_ENABLED must be true to persist data", error_code="PERSISTENCE_DISABLED")
    if dataset not in {"bhxh", "camera"}:
        raise PersistenceError(f"Unsupported query dataset for persistence: {dataset}")

    manifest, jsonl_path = _load_and_verify_artifact(
        settings, dataset=dataset, artifact_id=run_id, expected_filename="data.jsonl"
    )
    if manifest.get("status") != "completed":
        raise PersistenceError("Refusing to import incomplete query export", error_code="INCOMPLETE_ARTIFACT")

    initialize_out_schema(settings.db)
    expected_records = int(manifest["record_count"])
    import_run_id = str(uuid.uuid4())
    started_at = utc_now_iso()

    cols = BHXH_COLS if dataset == "bhxh" else CAMERA_COLS
    table_name = "public.out_social_insurance" if dataset == "bhxh" else "public.out_camera_observations"
    col_list = ", ".join((*cols, "out_source_run_id"))
    placeholders = ", ".join(["%s"] * (len(cols) + 1))

    if dataset == "bhxh":
        insert_sql = (
            f"INSERT INTO {table_name} ({col_list}) VALUES ({placeholders}) "
            "ON CONFLICT (insurance_number, insurance_start_date, employer_tax_token) DO NOTHING"
        )
        select_existing_sql = (
            f"SELECT {', '.join(cols)} FROM {table_name} "
            "WHERE insurance_number = %s AND insurance_start_date = %s AND employer_tax_token = %s"
        )
    else:
        insert_sql = (
            f"INSERT INTO {table_name} ({col_list}) VALUES ({placeholders}) "
            "ON CONFLICT (observation_id) DO NOTHING"
        )
        select_existing_sql = f"SELECT {', '.join(cols)} FROM {table_name} WHERE observation_id = %s"

    inserted = 0
    skipped = 0
    processed = 0

    conn = _connect_out_db(settings.db, autocommit=False)
    try:
        with conn.transaction():
            validate_out_schema(conn)
            with jsonl_path.open("r", encoding="utf-8") as fp, conn.cursor() as cur:
                for line in fp:
                    if not line.strip():
                        continue
                    raw_row = json.loads(line)
                    norm = _normalize_bhxh_row(raw_row) if dataset == "bhxh" else _normalize_camera_row(raw_row)
                    values = [norm[c] for c in cols] + [run_id]
                    cur.execute(insert_sql, values)
                    if cur.rowcount == 1:
                        inserted += 1
                    else:
                        # Conflict policy: identical existing row -> skip; differing content -> fail & roll back!
                        if dataset == "bhxh":
                            cur.execute(
                                select_existing_sql,
                                (norm["insurance_number"], norm["insurance_start_date"], norm["employer_tax_token"]),
                            )
                        else:
                            cur.execute(select_existing_sql, (norm["observation_id"],))
                        existing = cur.fetchone()
                        if existing is None:
                            raise PersistenceError("Concurrent row deletion during conflict check", error_code="CONFLICT")
                        for c in cols:
                            ev = existing[c]
                            nv = norm[c]
                            if isinstance(ev, datetime) and isinstance(nv, datetime):
                                same = ev.astimezone(timezone.utc) == nv.astimezone(timezone.utc)
                            else:
                                same = ev == nv
                            if not same:
                                raise PersistenceError(
                                    f"Conflicting {dataset} record detected for existing source key on column {c}; rolling back",
                                    error_code="RECORD_CONFLICT",
                                )
                        skipped += 1
                    processed += 1

                if processed != expected_records:
                    raise PersistenceError(
                        f"Imported row count ({processed}) does not match export manifest ({expected_records})",
                        error_code="ROW_COUNT_MISMATCH",
                    )

                completed_at = utc_now_iso()
                cur.execute(
                    """
                    INSERT INTO public.out_processing_runs
                        (run_id, dataset, source_type, started_at, completed_at,
                         record_count, inserted_count, skipped_count, status, error_code)
                    VALUES (%s, %s, 'query', %s, %s, %s, %s, %s, 'completed', NULL)
                    """,
                    (import_run_id, dataset, started_at, completed_at, processed, inserted, skipped),
                )
    finally:
        conn.close()

    result = {
        "import_run_id": import_run_id,
        "source_run_id": run_id,
        "dataset": dataset,
        "record_count": processed,
        "inserted_count": inserted,
        "skipped_count": skipped,
        "status": "completed",
    }
    LOGGER.info(
        "dataset=%s run_id=%s records=%d inserted=%d skipped=%d status=persisted",
        dataset,
        run_id,
        processed,
        inserted,
        skipped,
    )
    return result


def persist_batch_csv(settings: OutSettings, *, dataset: str, batch_id: str) -> dict[str, Any]:
    """Transactionally import a verified Telecom or Vehicle CSV batch snapshot into OUT PostgreSQL."""
    if not settings.persistence_enabled or settings.db is None:
        raise PersistenceError("OUT_PERSISTENCE_ENABLED must be true to persist data", error_code="PERSISTENCE_DISABLED")
    if dataset not in {"telecom", "vehicle"}:
        raise PersistenceError(f"Unsupported batch dataset for persistence: {dataset}")

    manifest, csv_path = _load_and_verify_artifact(
        settings, dataset=dataset, artifact_id=batch_id, expected_filename="data.csv"
    )
    expected_sha = str(manifest["sha256"])
    expected_size = int(manifest["size_bytes"])
    expected_rows = int(manifest["row_count"])

    initialize_out_schema(settings.db)
    import_run_id = str(uuid.uuid4())
    started_at = utc_now_iso()

    cols = TELECOM_COLS if dataset == "telecom" else VEHICLE_COLS
    table_name = "public.out_telecom_customers" if dataset == "telecom" else "public.out_vehicle_registrations"
    col_list = ", ".join(("batch_id", *cols))
    placeholders = ", ".join(["%s"] * (len(cols) + 1))
    insert_sql = f"INSERT INTO {table_name} ({col_list}) VALUES ({placeholders})"

    conn = _connect_out_db(settings.db, autocommit=False)
    try:
        with conn.transaction():
            validate_out_schema(conn)
            with conn.cursor() as cur:
                # Serialize concurrent imports for the same (dataset, batch_id) even before a row exists (OUT-002).
                cur.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"out_batch:{dataset}:{batch_id}",),
                )
                # Check idempotency / checksum conflict on (dataset, batch_id)
                cur.execute(
                    """
                    SELECT sha256, size_bytes, row_count
                    FROM public.out_processed_batches
                    WHERE dataset = %s AND batch_id = %s
                    FOR UPDATE
                    """,
                    (dataset, batch_id),
                )
                existing_batch = cur.fetchone()
                if existing_batch is not None:
                    if existing_batch["sha256"] != expected_sha or int(existing_batch["size_bytes"]) != expected_size:
                        raise PersistenceError(
                            f"Batch ({dataset}, {batch_id}) was already imported with a conflicting checksum/size",
                            error_code="BATCH_CHECKSUM_CONFLICT",
                        )
                    completed_at = utc_now_iso()
                    cur.execute(
                        """
                        INSERT INTO public.out_processing_runs
                            (run_id, dataset, source_type, started_at, completed_at,
                             record_count, inserted_count, skipped_count, status, error_code)
                        VALUES (%s, %s, 'batch', %s, %s, %s, 0, %s, 'skipped_duplicate_batch', NULL)
                        """,
                        (import_run_id, dataset, started_at, completed_at, expected_rows, expected_rows),
                    )
                    return {
                        "import_run_id": import_run_id,
                        "dataset": dataset,
                        "batch_id": batch_id,
                        "record_count": expected_rows,
                        "inserted_count": 0,
                        "skipped_count": expected_rows,
                        "status": "skipped_duplicate_batch",
                    }

                inserted = 0
                batch_buffer: list[list[Any]] = []
                with csv_path.open("r", encoding="utf-8-sig", newline="") as fp:
                    reader = csv.reader(fp)
                    try:
                        header = next(reader)
                    except StopIteration as exc:
                        raise PersistenceError("Downloaded CSV is missing header row") from exc
                    if tuple(header) != cols:
                        raise PersistenceError(
                            f"CSV header mismatch for {dataset} (expected {len(cols)} columns, got {len(header)})",
                            error_code="CSV_HEADER_MISMATCH",
                        )

                    for line_num, raw_vals in enumerate(reader, start=2):
                        if len(raw_vals) != len(cols):
                            raise PersistenceError(
                                f"Malformed CSV row at line {line_num}: expected {len(cols)} cols, got {len(raw_vals)}",
                                error_code="CSV_ROW_MALFORMED",
                            )
                        row_map = dict(zip(cols, raw_vals, strict=True))
                        if dataset == "telecom":
                            parsed_row: list[Any] = [batch_id]
                            for c in cols:
                                v = row_map[c]
                                if c in ("document_issue_date", "date_of_birth"):
                                    parsed_row.append(date.fromisoformat(v.strip()))
                                elif c == "document_expiry_date":
                                    parsed_row.append(_parse_optional_iso_date(v))
                                elif c == "sim_activated_at":
                                    parsed_row.append(_parse_vn_csv_datetime(v))
                                else:
                                    parsed_row.append(v)
                        else:
                            parsed_row = [batch_id]
                            for c in cols:
                                v = row_map[c]
                                if c in ("owner_document_issue_date", "registered_owner_dob", "plate_registration_date"):
                                    parsed_row.append(date.fromisoformat(v.strip()))
                                elif c in ("created_at", "source_updated_at"):
                                    parsed_row.append(_parse_vn_csv_datetime(v))
                                elif c == "manufacture_year":
                                    parsed_row.append(int(v.strip()))
                                else:
                                    parsed_row.append(v)

                        batch_buffer.append(parsed_row)
                        if len(batch_buffer) >= 500:
                            cur.executemany(insert_sql, batch_buffer)
                            inserted += len(batch_buffer)
                            batch_buffer.clear()

                    if batch_buffer:
                        cur.executemany(insert_sql, batch_buffer)
                        inserted += len(batch_buffer)
                        batch_buffer.clear()

                if inserted != expected_rows:
                    raise PersistenceError(
                        f"CSV row count ({inserted}) disagrees with batch manifest ({expected_rows}); rolling back",
                        error_code="ROW_COUNT_MISMATCH",
                    )

                completed_at = utc_now_iso()
                cur.execute(
                    """
                    INSERT INTO public.out_processed_batches
                        (dataset, batch_id, sha256, size_bytes, row_count)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (dataset, batch_id, expected_sha, expected_size, inserted),
                )
                cur.execute(
                    """
                    INSERT INTO public.out_processing_runs
                        (run_id, dataset, source_type, started_at, completed_at,
                         record_count, inserted_count, skipped_count, status, error_code)
                    VALUES (%s, %s, 'batch', %s, %s, %s, %s, 0, 'completed', NULL)
                    """,
                    (import_run_id, dataset, started_at, completed_at, inserted, inserted),
                )
    finally:
        conn.close()

    result = {
        "import_run_id": import_run_id,
        "dataset": dataset,
        "batch_id": batch_id,
        "record_count": inserted,
        "inserted_count": inserted,
        "skipped_count": 0,
        "status": "completed",
    }
    LOGGER.info(
        "dataset=%s batch_id=%s rows=%d status=persisted",
        dataset,
        batch_id,
        inserted,
    )
    return result
