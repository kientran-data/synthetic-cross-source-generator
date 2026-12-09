"""Unit tests for OUT Persistence (UT-008): validation, key/duplicate/conflict handling, mock tx commit/rollback, metadata."""

from __future__ import annotations

from contextlib import contextmanager
import csv
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import io
import json
import pathlib
import sys
import tempfile
from typing import Any
import unittest
from unittest.mock import patch

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from _service_loader import REPO_ROOT, ensure_service_package_root  # noqa: E402

ensure_service_package_root("out_consumer")

from out_consumer.config import OutDatabaseSettings, OutSettings  # noqa: E402
from out_consumer.persistence import (  # noqa: E402
    BHXH_COLS,
    CAMERA_COLS,
    OUT_INIT_SQL_FILES,
    REQUIRED_OUT_TABLES,
    TELECOM_COLS,
    VEHICLE_COLS,
    PersistenceError,
    _normalize_bhxh_row,
    _normalize_camera_row,
    _parse_iso_utc,
    _parse_vn_csv_datetime,
    initialize_out_schema,
    persist_batch_csv,
    persist_query_export,
    validate_out_schema,
)

RUN_UUID = "be8b59a8-9d0d-4715-ad92-c4e2231a407f"
BATCH_UUID = "e85330ce-a987-4e11-8ef7-25a30e0dc2ec"


def _db_settings() -> OutDatabaseSettings:
    return OutDatabaseSettings(
        host="out-postgres",
        port=5432,
        dbname="out_db",
        user="out_user",
        password="OutDbUnitTestPassword!",
        sql_dir=REPO_ROOT / "database" / "out_init",
    )


def _out_settings(data_dir: pathlib.Path, *, enabled: bool = True) -> OutSettings:
    return OutSettings(
        gateway_url="http://127.0.0.1:8088",
        data_dir=data_dir,
        persistence_enabled=enabled,
        db=_db_settings() if enabled else None,
    )


def _sample_bhxh_record(ins_no: str = "0012345678", full_name: str = "Nguyễn Văn A") -> dict[str, Any]:
    row = {c: f"val_{c}" for c in BHXH_COLS}
    row["insurance_start_date"] = "2025-06-15"
    row["date_of_birth"] = "1990-02-14"
    row["insurance_number"] = ins_no
    row["employer_tax_token"] = "0102030405"
    row["full_name"] = full_name
    row["insurance_salary"] = "15000000.00"
    return row


def _sample_camera_record(obs_id: str = "OBS0000001") -> dict[str, Any]:
    row = {c: f"val_{c}" for c in CAMERA_COLS}
    row["observation_id"] = obs_id
    row["latitude"] = 10.77
    row["longitude"] = 106.70
    row["confidence_score"] = 0.95
    row["speed_kph"] = 42.5
    row["lane_number"] = 2
    row["observed_at"] = "2026-10-22T01:15:30Z"
    row["source_updated_at"] = "2026-10-22T01:16:00Z"
    return row


def _write_query_artifact(
    base_dir: pathlib.Path,
    dataset: str,
    run_id: str,
    rows: list[dict[str, Any]],
    *,
    status: str = "completed",
    manifest_record_count: int | None = None,
) -> pathlib.Path:
    run_dir = base_dir / dataset / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    raw = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    (run_dir / "data.jsonl").write_bytes(raw)
    manifest = {
        "schema_version": 1,
        "run_id": run_id,
        "dataset": dataset,
        "source_type": "query",
        "record_count": len(rows) if manifest_record_count is None else manifest_record_count,
        "column_count": len(BHXH_COLS) if dataset == "bhxh" else len(CAMERA_COLS),
        "size_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "status": status,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return run_dir


def _write_batch_artifact(
    base_dir: pathlib.Path,
    dataset: str,
    batch_id: str,
    rows: list[dict[str, str]],
    *,
    header: tuple[str, ...] | None = None,
    manifest_row_count: int | None = None,
) -> tuple[pathlib.Path, str, int]:
    cols = header if header is not None else (TELECOM_COLS if dataset == "telecom" else VEHICLE_COLS)
    batch_dir = base_dir / dataset / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(list(cols))
    for r in rows:
        w.writerow([r[c] for c in cols])
    raw = buf.getvalue().encode("utf-8")
    (batch_dir / "data.csv").write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    manifest = {
        "schema_version": 1,
        "batch_id": batch_id,
        "dataset": dataset,
        "size_bytes": len(raw),
        "verified_size_bytes": len(raw),
        "row_count": len(rows) if manifest_row_count is None else manifest_row_count,
        "sha256": sha,
        "verified_sha256": sha,
        "status": "verified",
    }
    (batch_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return batch_dir, sha, len(raw)


def _sample_telecom_csv_row(msisdn: str = "0912345678") -> dict[str, str]:
    row = {c: f"t_{c}" for c in TELECOM_COLS}
    row["msisdn"] = msisdn
    row["document_issue_date"] = "2020-05-01"
    row["date_of_birth"] = "1992-08-10"
    row["document_expiry_date"] = ""
    row["sim_activated_at"] = "15-06-2025 08:30:00"
    return row


def _sample_vehicle_csv_row(plate: str = "30A12345") -> dict[str, str]:
    row = {c: f"v_{c}" for c in VEHICLE_COLS}
    row["plate_number"] = plate
    row["owner_document_issue_date"] = "2019-03-15"
    row["registered_owner_dob"] = "1988-11-20"
    row["plate_registration_date"] = "2024-01-10"
    row["created_at"] = "10-01-2024 09:00:00"
    row["source_updated_at"] = "10-01-2024 09:15:00"
    row["manufacture_year"] = "2023"
    return row


class MockOutCursor:
    """Simulated psycopg cursor tracking SQL calls, locks, inserts, conflicts, and metadata."""

    def __init__(self, conn: MockOutConnection) -> None:
        self._conn = conn
        self.rowcount = 0
        self._rows: list[dict[str, Any]] = []
        self._one: dict[str, Any] | None = None

    def __enter__(self) -> MockOutCursor:
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        norm_sql = " ".join(sql.split())
        self._conn.executed.append((norm_sql, params))
        self.rowcount = 0
        self._rows = []
        self._one = None

        if "FROM information_schema.columns" in norm_sql:
            tbl = params[0]
            cols = self._conn.schema_tables.get(tbl, set())
            self._rows = [{"column_name": c} for c in sorted(cols)]
        elif "pg_advisory_xact_lock" in norm_sql:
            self._conn.advisory_locks.append(params[0])
        elif norm_sql.startswith("SELECT sha256, size_bytes, row_count FROM public.out_processed_batches"):
            key = (params[0], params[1])
            self._one = self._conn.processed_batches.get(key)
        elif norm_sql.startswith("INSERT INTO public.out_social_insurance"):
            rec = dict(zip(BHXH_COLS, params[:-1], strict=True))
            pk = (rec["insurance_number"], rec["insurance_start_date"], rec["employer_tax_token"])
            if pk in self._conn.bhxh_rows:
                self.rowcount = 0
            else:
                self._conn.bhxh_rows[pk] = rec
                self.rowcount = 1
        elif norm_sql.startswith("SELECT ") and "FROM public.out_social_insurance WHERE" in norm_sql:
            self._one = self._conn.bhxh_rows.get(tuple(params))
        elif norm_sql.startswith("INSERT INTO public.out_camera_observations"):
            rec = dict(zip(CAMERA_COLS, params[:-1], strict=True))
            pk = rec["observation_id"]
            if pk in self._conn.camera_rows:
                self.rowcount = 0
            else:
                self._conn.camera_rows[pk] = rec
                self.rowcount = 1
        elif norm_sql.startswith("SELECT ") and "FROM public.out_camera_observations WHERE" in norm_sql:
            self._one = self._conn.camera_rows.get(params[0])
        elif norm_sql.startswith("INSERT INTO public.out_processed_batches"):
            ds, bid, sha, sz, rc = params
            self._conn.processed_batches[(ds, bid)] = {"sha256": sha, "size_bytes": sz, "row_count": rc}
            self.rowcount = 1
        elif norm_sql.startswith("INSERT INTO public.out_processing_runs"):
            self._conn.processing_runs.append(params)
            self.rowcount = 1

    def executemany(self, sql: str, seq_params: list[list[Any]]) -> None:
        norm_sql = " ".join(sql.split())
        self._conn.executed.append((norm_sql, f"executemany:{len(seq_params)}"))
        if "out_telecom_customers" in norm_sql:
            self._conn.telecom_rows.extend(seq_params)
        elif "out_vehicle_registrations" in norm_sql:
            self._conn.vehicle_rows.extend(seq_params)
        self.rowcount = len(seq_params)

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def fetchone(self) -> dict[str, Any] | None:
        return self._one


class MockOutConnection:
    """Simulated transactional psycopg connection tracking commit vs rollback semantics."""

    def __init__(self, *, schema_tables: dict[str, set[str]] | None = None) -> None:
        self.schema_tables: dict[str, set[str]] = (
            {k: set(v) for k, v in REQUIRED_OUT_TABLES.items()}
            if schema_tables is None
            else schema_tables
        )
        self.executed: list[tuple[str, Any]] = []
        self.advisory_locks: list[str] = []
        self.bhxh_rows: dict[tuple[Any, ...], dict[str, Any]] = {}
        self.camera_rows: dict[str, dict[str, Any]] = {}
        self.telecom_rows: list[list[Any]] = []
        self.vehicle_rows: list[list[Any]] = []
        self.processed_batches: dict[tuple[str, str], dict[str, Any]] = {}
        self.processing_runs: list[Any] = []
        self.tx_committed = 0
        self.tx_rolled_back = 0
        self.closed = False

    def cursor(self) -> MockOutCursor:
        return MockOutCursor(self)

    @contextmanager
    def transaction(self):
        # Snapshot mutable tables so rollback visibly reverts in-memory state too
        snap = (
            dict(self.bhxh_rows),
            dict(self.camera_rows),
            list(self.telecom_rows),
            list(self.vehicle_rows),
            dict(self.processed_batches),
            list(self.processing_runs),
        )
        try:
            yield
        except Exception:
            (
                self.bhxh_rows,
                self.camera_rows,
                self.telecom_rows,
                self.vehicle_rows,
                self.processed_batches,
                self.processing_runs,
            ) = snap
            self.tx_rolled_back += 1
            raise
        else:
            self.tx_committed += 1

    def close(self) -> None:
        self.closed = True


class TestOutPersistenceValidationAndSchema(unittest.TestCase):
    def test_input_validation_normalization_and_schema_checks(self) -> None:
        # Timestamp & normalization helpers
        dt_utc = _parse_iso_utc("2026-10-22T08:15:30+07:00")
        self.assertEqual(dt_utc, datetime(2026, 10, 22, 1, 15, 30, tzinfo=timezone.utc))
        with self.assertRaises(PersistenceError) as ctx_naive:
            _parse_iso_utc("2026-10-22T08:15:30")
        self.assertEqual(ctx_naive.exception.error_code, "INVALID_TIMESTAMP")

        vn_dt = _parse_vn_csv_datetime("15-06-2025 08:30:00")
        self.assertEqual(vn_dt.astimezone(timezone.utc), datetime(2025, 6, 15, 1, 30, 0, tzinfo=timezone.utc))
        with self.assertRaises(PersistenceError):
            _parse_vn_csv_datetime("2025-06-15 08:30:00")

        norm_b = _normalize_bhxh_row(_sample_bhxh_record())
        self.assertEqual(norm_b["insurance_start_date"], date(2025, 6, 15))
        self.assertEqual(norm_b["insurance_salary"], Decimal("15000000.00"))

        norm_c = _normalize_camera_row(_sample_camera_record())
        self.assertEqual(norm_c["lane_number"], 2)
        self.assertEqual(norm_c["observed_at"], datetime(2026, 10, 22, 1, 15, 30, tzinfo=timezone.utc))

        # Schema validator detects missing table & missing column
        conn_missing = MockOutConnection(schema_tables={})
        with self.assertRaises(PersistenceError) as ctx_miss:
            validate_out_schema(conn_missing)
        self.assertEqual(ctx_miss.exception.error_code, "OUT_SCHEMA_MISSING")

        partial_schema = {k: set(v) for k, v in REQUIRED_OUT_TABLES.items()}
        partial_schema["out_social_insurance"].remove("insurance_salary")
        conn_mismatch = MockOutConnection(schema_tables=partial_schema)
        with self.assertRaises(PersistenceError) as ctx_mm:
            validate_out_schema(conn_mismatch)
        self.assertEqual(ctx_mm.exception.error_code, "OUT_SCHEMA_MISMATCH")

        # initialize_out_schema executes all 5 real SQL files from database/out_init/
        conn_init = MockOutConnection()
        with patch("out_consumer.persistence._connect_out_db", return_value=conn_init):
            initialize_out_schema(_db_settings())
        self.assertTrue(conn_init.closed)
        ddl_calls = [sql for sql, _ in conn_init.executed if "CREATE TABLE IF NOT EXISTS" in sql]
        self.assertEqual(len(ddl_calls), len(OUT_INIT_SQL_FILES))

    def test_precondition_and_tampered_artifact_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            # Persistence disabled
            disabled = _out_settings(tmp_dir, enabled=False)
            with self.assertRaises(PersistenceError) as ctx_dis:
                persist_query_export(disabled, dataset="bhxh", run_id=RUN_UUID)
            self.assertEqual(ctx_dis.exception.error_code, "PERSISTENCE_DISABLED")

            enabled = _out_settings(tmp_dir, enabled=True)
            # Missing artifact
            with self.assertRaises(PersistenceError) as ctx_nf:
                persist_query_export(enabled, dataset="bhxh", run_id=RUN_UUID)
            self.assertEqual(ctx_nf.exception.error_code, "ARTIFACT_NOT_FOUND")

            # Tampered artifact fails SHA-256 re-verification BEFORE DB connect
            run_dir = _write_query_artifact(tmp_dir, "bhxh", RUN_UUID, [_sample_bhxh_record()])
            (run_dir / "data.jsonl").write_bytes(b'{"tampered": true}\n')
            with self.assertRaises(PersistenceError) as ctx_int:
                persist_query_export(enabled, dataset="bhxh", run_id=RUN_UUID)
            self.assertEqual(ctx_int.exception.error_code, "ARTIFACT_INTEGRITY_FAILED")

            # Incomplete export manifest rejected
            _write_query_artifact(tmp_dir, "bhxh", RUN_UUID, [_sample_bhxh_record()], status="failed")
            with self.assertRaises(PersistenceError) as ctx_inc:
                persist_query_export(enabled, dataset="bhxh", run_id=RUN_UUID)
            self.assertEqual(ctx_inc.exception.error_code, "INCOMPLETE_ARTIFACT")


class TestOutPersistenceQueryAndBatchTransactions(unittest.TestCase):
    def test_query_export_insert_duplicate_skip_conflict_rollback_and_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            settings = _out_settings(tmp_dir, enabled=True)
            conn = MockOutConnection()

            _write_query_artifact(
                tmp_dir, "bhxh", RUN_UUID, [_sample_bhxh_record("0012345678"), _sample_bhxh_record("0099999999")]
            )

            with (
                patch("out_consumer.persistence.initialize_out_schema", return_value=None),
                patch("out_consumer.persistence._connect_out_db", return_value=conn),
            ):
                # 1. Fresh insert commits 2 rows + 1 out_processing_runs metadata row
                res1 = persist_query_export(settings, dataset="bhxh", run_id=RUN_UUID)
                self.assertEqual(res1["inserted_count"], 2)
                self.assertEqual(res1["skipped_count"], 0)
                self.assertEqual(res1["status"], "completed")
                self.assertEqual(conn.tx_committed, 1)
                self.assertEqual(len(conn.bhxh_rows), 2)
                self.assertEqual(len(conn.processing_runs), 1)

                # 2. Re-importing identical rows skips safely (inserted=0, skipped=2)
                res2 = persist_query_export(settings, dataset="bhxh", run_id=RUN_UUID)
                self.assertEqual(res2["inserted_count"], 0)
                self.assertEqual(res2["skipped_count"], 2)
                self.assertEqual(conn.tx_committed, 2)
                self.assertEqual(len(conn.processing_runs), 2)

                # 3. Conflicting content on existing composite PK raises RECORD_CONFLICT & rolls back!
                conflict_run = "11111111-1111-4111-8111-111111111111"
                _write_query_artifact(
                    tmp_dir,
                    "bhxh",
                    conflict_run,
                    [_sample_bhxh_record("0088888888"), _sample_bhxh_record("0012345678", full_name="ALTERED")],
                )
                with self.assertRaises(PersistenceError) as ctx_conf:
                    persist_query_export(settings, dataset="bhxh", run_id=conflict_run)
                self.assertEqual(ctx_conf.exception.error_code, "RECORD_CONFLICT")
                self.assertEqual(conn.tx_rolled_back, 1)
                # First row from the failed run was rolled back cleanly
                self.assertEqual(len(conn.bhxh_rows), 2)
                self.assertEqual(len(conn.processing_runs), 2)

                # 4. Manifest row-count mismatch rolls back
                bad_count_run = "22222222-2222-4222-8222-222222222222"
                _write_query_artifact(
                    tmp_dir, "camera", bad_count_run, [_sample_camera_record("OBS_1")], manifest_record_count=5
                )
                with self.assertRaises(PersistenceError) as ctx_cnt:
                    persist_query_export(settings, dataset="camera", run_id=bad_count_run)
                self.assertEqual(ctx_cnt.exception.error_code, "ROW_COUNT_MISMATCH")
                self.assertEqual(conn.tx_rolled_back, 2)
                self.assertEqual(len(conn.camera_rows), 0)

    def test_batch_csv_advisory_lock_idempotency_conflict_rollback_and_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            settings = _out_settings(tmp_dir, enabled=True)
            conn = MockOutConnection()

            _write_batch_artifact(
                tmp_dir, "telecom", BATCH_UUID, [_sample_telecom_csv_row("0912345678"), _sample_telecom_csv_row("0987654321")]
            )

            with (
                patch("out_consumer.persistence.initialize_out_schema", return_value=None),
                patch("out_consumer.persistence._connect_out_db", return_value=conn),
            ):
                # 1. Fresh Telecom batch acquires advisory lock, inserts 2 rows + processed_batches + processing_runs
                r1 = persist_batch_csv(settings, dataset="telecom", batch_id=BATCH_UUID)
                self.assertEqual(r1["inserted_count"], 2)
                self.assertEqual(r1["skipped_count"], 0)
                self.assertEqual(r1["status"], "completed")
                self.assertEqual(conn.tx_committed, 1)
                self.assertEqual(conn.advisory_locks[-1], f"out_batch:telecom:{BATCH_UUID}")
                self.assertEqual(len(conn.telecom_rows), 2)
                self.assertIn(("telecom", BATCH_UUID), conn.processed_batches)
                self.assertEqual(len(conn.processing_runs), 1)

                # Verify advisory lock was executed BEFORE SELECT ... FROM out_processed_batches
                sqls = [s for s, _ in conn.executed]
                lock_idx = next(i for i, s in enumerate(sqls) if "pg_advisory_xact_lock" in s)
                sel_idx = next(i for i, s in enumerate(sqls) if "FROM public.out_processed_batches" in s)
                self.assertLess(lock_idx, sel_idx)

                # 2. Identical re-import returns skipped_duplicate_batch with 0 inserts
                r2 = persist_batch_csv(settings, dataset="telecom", batch_id=BATCH_UUID)
                self.assertEqual(r2["status"], "skipped_duplicate_batch")
                self.assertEqual(r2["inserted_count"], 0)
                self.assertEqual(r2["skipped_count"], 2)
                self.assertEqual(len(conn.telecom_rows), 2)
                self.assertEqual(conn.tx_committed, 2)

                # 3. Same batch_id with altered content/checksum raises BATCH_CHECKSUM_CONFLICT & rolls back
                _write_batch_artifact(tmp_dir, "telecom", BATCH_UUID, [_sample_telecom_csv_row("0900000000")])
                with self.assertRaises(PersistenceError) as ctx_chk:
                    persist_batch_csv(settings, dataset="telecom", batch_id=BATCH_UUID)
                self.assertEqual(ctx_chk.exception.error_code, "BATCH_CHECKSUM_CONFLICT")
                self.assertEqual(conn.tx_rolled_back, 1)
                self.assertEqual(len(conn.telecom_rows), 2)

                # 4. Vehicle batch CSV parses dates, VN datetimes, and int manufacture_year cleanly
                veh_id = "be0850ff-f2b6-4aa1-a41a-46fc33a7e9f2"
                _write_batch_artifact(tmp_dir, "vehicle", veh_id, [_sample_vehicle_csv_row("30A12345")])
                r_veh = persist_batch_csv(settings, dataset="vehicle", batch_id=veh_id)
                self.assertEqual(r_veh["inserted_count"], 1)
                self.assertEqual(len(conn.vehicle_rows), 1)
                # manufacture_year converted to int(2023)
                yr_idx = 1 + VEHICLE_COLS.index("manufacture_year")
                self.assertEqual(conn.vehicle_rows[0][yr_idx], 2023)

                # 5. CSV header mismatch triggers rollback
                bad_hdr_id = "33333333-3333-4333-8333-333333333333"
                _write_batch_artifact(
                    tmp_dir, "vehicle", bad_hdr_id, [], header=("wrong_col",), manifest_row_count=0
                )
                with self.assertRaises(PersistenceError) as ctx_hdr:
                    persist_batch_csv(settings, dataset="vehicle", batch_id=bad_hdr_id)
                self.assertEqual(ctx_hdr.exception.error_code, "CSV_HEADER_MISMATCH")
                self.assertEqual(conn.tx_rolled_back, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
