"""Comprehensive unit tests for Camera Query API v2 (STEP-05B & STEP-05C)."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import pathlib
import sys
from typing import Any
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

os.environ.setdefault("CAMERA_QUERY_API_KEY", "LegacyV1TestKey_0123456789abcdef")

import psycopg  # noqa: E402
from psycopg_pool import PoolTimeout  # noqa: E402

from _service_loader import load_service_modules  # noqa: E402

_cam_mods = load_service_modules("camera_query_api")
cam_main = _cam_mods["main"]
CameraV2Settings = _cam_mods["v2_config"].CameraV2Settings
PoolNotOpenError = _cam_mods["v2_database"].PoolNotOpenError
classify_database_error = _cam_mods["v2_database"].classify_database_error
CAMERA_OBSERVATION_COLUMNS = _cam_mods["v2_queries"].CAMERA_OBSERVATION_COLUMNS
build_camera_v2_queries = _cam_mods["v2_queries"].build_camera_v2_queries
CameraObservationRecord = _cam_mods["v2_schemas"].CameraObservationRecord
parse_v2_time_bound = _cam_mods["v2_schemas"].parse_v2_time_bound

V2_TOKEN = "CameraV2_Static_Bearer_Token_UnitTest_0123456789abcd"


def _v2_env(**overrides: str) -> dict[str, str]:
    base = {
        "CAMERA_QUERY_V2_ENABLED": "true",
        "CAMERA_QUERY_V2_BEARER_TOKEN": V2_TOKEN,
        "CAMERA_QUERY_V2_DB_HOST": "127.0.0.1",
        "CAMERA_QUERY_V2_DB_PORT": "5432",
        "CAMERA_QUERY_V2_DB_NAME": "postgres",
        "CAMERA_QUERY_V2_DB_USER": "camera_query_ro",
        "CAMERA_QUERY_V2_DB_PASSWORD": "CameraV2SecretDbPassword!",
        "CAMERA_QUERY_V2_POOL_MIN_SIZE": "2",
        "CAMERA_QUERY_V2_POOL_MAX_SIZE": "10",
        "CAMERA_QUERY_V2_POOL_TIMEOUT": "5",
        "CAMERA_QUERY_V2_CONNECT_TIMEOUT": "5",
        "CAMERA_QUERY_V2_STATEMENT_TIMEOUT_MS": "5000",
        "LOG_LEVEL": "INFO",
    }
    base.update(overrides)
    return base


def _sample_obs(
    *,
    observation_id: str = "OBS0000001",
    camera_id: str = "CAM_HN_PVD_03",
    road_name: str = "Đường Phạm Văn Đồng",
    observed_at: datetime = datetime(2026, 10, 22, 1, 15, 30, tzinfo=timezone.utc),
    source_updated_at: datetime = datetime(2026, 10, 22, 1, 16, 45, 250000, tzinfo=timezone.utc),
) -> dict[str, Any]:
    return {
        "observation_id": observation_id,
        "camera_id": camera_id,
        "location_code": "LOC_CAM_0003",
        "camera_name": "Camera Phạm Văn Đồng 03",
        "road_name": road_name,
        "province_name": "Thành phố Hà Nội",
        "latitude": 21.0521,
        "longitude": 105.7812,
        "observed_at": observed_at,
        "detected_plate_number": "30A12345",
        "detected_plate_color": "Trắng",
        "detected_vehicle_type": "Ô tô",
        "confidence_score": 0.965,
        "speed_kph": 42.5,
        "lane_number": 2,
        "image_snapshot_path": "synthetic://camera-ai/2026/10/22/CAM_HN_PVD_03/OBS0000001/frame.jpg",
        "observation_direction": "Bắc → Nam",
        "camera_location_address": "Đường Phạm Văn Đồng, Thành phố Hà Nội",
        "camera_managing_agency": "Phòng CSGT Công an TP Hà Nội",
        "source_updated_at": source_updated_at,
        "plate_crop_image_path": "synthetic://camera-ai/2026/10/22/CAM_HN_PVD_03/OBS0000001/plate_crop.jpg",
    }


async def _asgi_get(
    app: Any,
    path: str,
    *,
    query_string: str = "",
    headers: list[tuple[str, str]] | None = None,
) -> tuple[int, dict[str, str], dict[str, Any]]:
    status_code = 0
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        nonlocal status_code
        if msg["type"] == "http.response.start":
            status_code = int(msg["status"])
            for k, v in msg.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif msg["type"] == "http.response.body":
            chunks.append(msg.get("body", b""))

    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or [])]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string.encode("utf-8"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 0),
        "server": ("127.0.0.1", 8002),
    }
    await app(scope, receive, send)
    return status_code, resp_headers, json.loads(b"".join(chunks).decode("utf-8"))


class RecordingCursor:
    def __init__(self, db: FakeCameraV2DB) -> None:
        self._db = db
        self._one: dict[str, Any] | None = None
        self._rows: list[dict[str, Any]] = []

    def __enter__(self) -> RecordingCursor:
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: list[Any] | None = None) -> None:
        self._db.executed.append((sql, list(params or [])))
        if self._db.query_error is not None:
            raise self._db.query_error
        if sql.startswith("SELECT COUNT(*)"):
            self._one = {"total_records": self._db.total_records}
            self._rows = []
        else:
            self._one = None
            self._rows = list(self._db.rows)

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class RecordingConnection:
    def __init__(self, db: FakeCameraV2DB) -> None:
        self._db = db

    def cursor(self) -> RecordingCursor:
        return RecordingCursor(self._db)


class FakeCameraV2DB:
    def __init__(self, rows: list[dict[str, Any]] | None = None, total_records: int | None = None) -> None:
        self.rows = rows if rows is not None else [_sample_obs()]
        self.total_records = len(self.rows) if total_records is None else total_records
        self.opened = False
        self.closed = False
        self.fail_connectivity = False
        self.fail_schema = False
        self.tx_enter_error: Exception | None = None
        self.query_error: Exception | None = None
        self.executed: list[tuple[str, list[Any]]] = []
        self.tx_started = 0
        self.tx_committed = 0
        self.tx_rolled_back = 0
        self.tx_released = 0

    def open(self) -> None:
        self.opened = True
        self.closed = False

    def close(self) -> None:
        self.closed = True
        self.opened = False

    def check_connection(self) -> None:
        if self.fail_connectivity:
            raise psycopg.OperationalError("simulated unreachable")

    def check_schema_accessible(self) -> None:
        if self.fail_schema:
            raise psycopg.errors.UndefinedColumn("simulated missing column")

    @contextmanager
    def read_only_repeatable_read_transaction(self):
        if self.tx_enter_error is not None:
            raise self.tx_enter_error
        self.tx_started += 1
        conn = RecordingConnection(self)
        try:
            yield conn
        except Exception:
            self.tx_rolled_back += 1
            raise
        else:
            self.tx_committed += 1
        finally:
            self.tx_released += 1


class TestV2ConfigAndTimestampSemantics(unittest.TestCase):
    def test_v2_config_validation_and_secret_masking(self) -> None:
        cfg = CameraV2Settings.from_env(_v2_env())
        self.assertEqual(cfg.pool_min_size, 2)
        self.assertEqual(cfg.pool_max_size, 10)
        for text in (repr(cfg), str(cfg), str(cfg.safe_summary())):
            self.assertNotIn("CameraV2SecretDbPassword!", text)
            self.assertNotIn(V2_TOKEN, text)

        for bad_overrides in (
            {"CAMERA_QUERY_V2_BEARER_TOKEN": "short"},
            {"CAMERA_QUERY_V2_BEARER_TOKEN": "A" * 30 + "TiếngViệt"},
            {"CAMERA_QUERY_V2_BEARER_TOKEN": "A" * 30 + "!@#$"},
            {"CAMERA_QUERY_V2_POOL_MIN_SIZE": "8", "CAMERA_QUERY_V2_POOL_MAX_SIZE": "4"},
            {"CAMERA_QUERY_V2_DB_HOST": ""},
        ):
            with self.assertRaises(ValueError):
                CameraV2Settings.from_env(_v2_env(**bad_overrides))

    def test_timestamp_parsing_vn_day_boundaries_and_utc_normalization(self) -> None:
        # Date-only in Asia/Ho_Chi_Minh: 2026-12-09 -> [2026-12-08T17:00:00Z, 2026-12-09T17:00:00Z)
        lo, lo_ex = parse_v2_time_bound("2026-12-09", "observed_at_from", is_upper=False)
        hi, hi_ex = parse_v2_time_bound("2026-12-09", "observed_at_to", is_upper=True)
        self.assertEqual(lo, datetime(2026, 12, 8, 17, 0, 0, tzinfo=timezone.utc))
        self.assertFalse(lo_ex)
        self.assertEqual(hi, datetime(2026, 12, 9, 17, 0, 0, tzinfo=timezone.utc))
        self.assertTrue(hi_ex)

        # Explicit TZ-aware datetime: inclusive upper bound, equivalent UTC & +07:00
        dt_z, z_ex = parse_v2_time_bound("2026-10-22T01:15:30.125Z", "observed_at_to", is_upper=True)
        dt_vn, vn_ex = parse_v2_time_bound("2026-10-22T08:15:30.125+07:00", "observed_at_to", is_upper=True)
        self.assertEqual(dt_z, dt_vn)
        self.assertFalse(z_ex)
        self.assertFalse(vn_ex)

    def test_sql_builder_21_columns_and_upper_bound_operator(self) -> None:
        self.assertEqual(len(CAMERA_OBSERVATION_COLUMNS), 21)
        c1, p1, s1, sp1 = build_camera_v2_queries(
            camera_id=None,
            road_name="Đường Phạm Văn Đồng",
            observed_at_from=datetime(2026, 10, 21, 17, 0, tzinfo=timezone.utc),
            observed_at_to=datetime(2026, 10, 24, 17, 0, tzinfo=timezone.utc),
            observed_at_to_exclusive=True,
            page=2,
            page_size=50,
        )
        self.assertNotIn("SELECT *", s1)
        self.assertIn("observed_at >= %s AND observed_at < %s", s1)
        self.assertIn("ORDER BY observed_at DESC, observation_id ASC", s1)
        self.assertEqual(p1, sp1[:3])
        self.assertEqual(sp1[3:], [50, 50])

        _, _, s2, _ = build_camera_v2_queries(
            camera_id="CAM_HN_PVD_03",
            road_name=None,
            observed_at_from=None,
            observed_at_to=datetime(2026, 10, 24, 17, 0, tzinfo=timezone.utc),
            observed_at_to_exclusive=False,
            page=1,
            page_size=50,
        )
        self.assertIn("observed_at <= %s", s2)


class TestV2AuthFilteringPaginationAndErrors(unittest.TestCase):
    def test_v2_health_and_bearer_auth_hardening(self) -> None:
        async def scenario() -> None:
            cfg = CameraV2Settings.from_env(_v2_env())
            db = FakeCameraV2DB()
            app = cam_main.create_app(v2_enabled=True, v2_settings=cfg, v2_db=db)

            async with app.router.lifespan_context(app):
                # v2 readiness endpoint unauthenticated
                st_h, _, bh = await _asgi_get(app, "/api/v2/camera/health")
                self.assertEqual(st_h, 200)
                self.assertEqual(bh, {"status": "ok", "database": "connected", "schema": "ready"})

                db.fail_schema = True
                st_hs, _, bhs = await _asgi_get(app, "/api/v2/camera/health")
                self.assertEqual(st_hs, 503)
                self.assertEqual(bhs, {"status": "unavailable", "database": "connected", "schema": "unavailable"})
                db.fail_schema = False

                db.fail_connectivity = True
                st_hd, _, bhd = await _asgi_get(app, "/api/v2/camera/health")
                self.assertEqual(st_hd, 503)
                self.assertEqual(bhd, {"status": "unavailable", "database": "unavailable", "schema": "unknown"})
                db.fail_connectivity = False

                qs = urlencode({"road_name": "Đường Phạm Văn Đồng"})
                # Case-insensitive scheme accepted
                for scheme in ("Bearer", "bearer", "BEARER"):
                    st, _, body = await _asgi_get(
                        app, "/api/v2/camera/observations", query_string=qs,
                        headers=[("Authorization", f"{scheme} {V2_TOKEN}")],
                    )
                    self.assertEqual(st, 200)
                    self.assertEqual(body["count"], 1)

                tx_before = db.tx_started
                bad_auths = [
                    [],
                    [("Authorization", f"Bearer {V2_TOKEN.swapcase()}")],
                    [("Authorization", f"Bearer {V2_TOKEN}!")],
                    [("Authorization", "Bearer " + "A" * 30 + "é")],
                    [("Authorization", f"Basic {V2_TOKEN}")],
                    [("Authorization", f"Bearer {V2_TOKEN}"), ("Authorization", f"Bearer {V2_TOKEN}")],
                    [("X-API-Key", cam_main.CAMERA_QUERY_API_KEY)],
                ]
                for hdrs in bad_auths:
                    st, rh, body = await _asgi_get(app, "/api/v2/camera/observations", query_string=qs, headers=hdrs)
                    self.assertEqual(st, 401)
                    self.assertEqual(rh.get("www-authenticate"), "Bearer")
                    self.assertEqual(body["detail"]["code"], "UNAUTHORIZED")
                    self.assertNotIn(V2_TOKEN, json.dumps(body))

                # Zero business SQL executed on unauthorized requests
                self.assertEqual(db.tx_started, tx_before)

        asyncio.run(scenario())

    def test_v2_validation_hardening_and_sqli_binding(self) -> None:
        async def scenario() -> None:
            cfg = CameraV2Settings.from_env(_v2_env())
            db = FakeCameraV2DB(rows=[], total_records=0)
            app = cam_main.create_app(v2_enabled=True, v2_settings=cfg, v2_db=db)
            auth = [("Authorization", f"Bearer {V2_TOKEN}")]

            async with app.router.lifespan_context(app):
                invalid_cases = [
                    ("", 400, "FILTER_REQUIRED"),
                    ("page=1&page_size=50", 400, "FILTER_REQUIRED"),
                    ("camera_id=", 422, "VALIDATION_ERROR"),
                    ("road_name=%20%20", 422, "VALIDATION_ERROR"),
                    (urlencode({"camera_id": "C" * 129}), 422, "VALIDATION_ERROR"),
                    (urlencode({"road_name": "R" * 257}), 422, "VALIDATION_ERROR"),
                    ("road_name=Test%00Null", 422, "VALIDATION_ERROR"),
                    ("observed_at_from=2026-10-22T08:00:00", 422, "VALIDATION_ERROR"),  # naive
                    ("observed_at_from=2026-02-30", 422, "VALIDATION_ERROR"),
                    ("observed_at_from=2026-10-22T08:00:00+25:00", 422, "VALIDATION_ERROR"),
                    ("observed_at_from=2026-10-25&observed_at_to=2026-10-22", 422, "INVALID_DATE_RANGE"),
                    ("observed_at_from=2026-10-22T10:00:00Z&observed_at_to=2026-10-22T09:59:59Z", 422, "INVALID_DATE_RANGE"),
                    # Mixed: from=2026-10-22T17:00:00Z (== 2026-10-23 00:00+07) with date-only to=2026-10-22 (< 2026-10-22T17:00:00Z)
                    ("observed_at_from=2026-10-22T17:00:00Z&observed_at_to=2026-10-22", 422, "INVALID_DATE_RANGE"),
                    ("road_name=Test&limit=10", 422, "VALIDATION_ERROR"),  # legacy limit rejected in v2
                    ("road_name=Test&offset=0", 422, "VALIDATION_ERROR"),  # legacy offset rejected in v2
                    ("road_name=A&road_name=B", 422, "VALIDATION_ERROR"),
                    ("road_name=A&page=0", 422, "VALIDATION_ERROR"),
                    ("road_name=A&page=-2", 422, "VALIDATION_ERROR"),
                    ("road_name=A&page=1.5", 422, "VALIDATION_ERROR"),
                    ("road_name=A&page=1e4", 422, "VALIDATION_ERROR"),
                    (urlencode({"road_name": "A", "page": "١"}), 422, "VALIDATION_ERROR"),
                    (f"road_name=A&page={'9' * 100}", 422, "VALIDATION_ERROR"),
                    (f"road_name=A&page={'9' * 5000}", 422, "VALIDATION_ERROR"),
                    ("road_name=A&page=999999999999999999&page_size=50", 422, "VALIDATION_ERROR"),
                    ("road_name=A&page_size=0", 422, "VALIDATION_ERROR"),
                    ("road_name=A&page_size=101", 422, "VALIDATION_ERROR"),
                ]
                for qs, exp_st, exp_code in invalid_cases:
                    st, _, body = await _asgi_get(app, "/api/v2/camera/observations", query_string=qs, headers=auth)
                    self.assertEqual(st, exp_st, f"qs={qs[:40]} got {st}: {body}")
                    self.assertEqual(body["detail"]["code"], exp_code)

                self.assertEqual(db.tx_started, 0)

                # SQL injection string safely bound
                sqli = "' OR '1'='1; --"
                st, _, body = await _asgi_get(
                    app, "/api/v2/camera/observations",
                    query_string=urlencode({"road_name": sqli}),
                    headers=auth,
                )
                self.assertEqual(st, 200)
                self.assertEqual(body["total_records"], 0)
                self.assertNotIn(sqli, db.executed[-1][0])
                self.assertEqual(db.executed[-1][1][0], sqli)

        asyncio.run(scenario())

    def test_v2_offset_optimization_errors_rollback_and_serialization(self) -> None:
        async def scenario() -> None:
            cfg = CameraV2Settings.from_env(_v2_env())
            db = FakeCameraV2DB(rows=[_sample_obs()], total_records=100)
            app = cam_main.create_app(v2_enabled=True, v2_settings=cfg, v2_db=db)
            auth = [("Authorization", f"Bearer {V2_TOKEN}")]

            async with app.router.lifespan_context(app):
                # offset < total -> 2 SQL (COUNT + SELECT) and ISO UTC Z serialization with fractional seconds
                db.executed.clear()
                st, _, body = await _asgi_get(
                    app, "/api/v2/camera/observations",
                    query_string="observed_at_from=2026-10-20&page=1&page_size=50",
                    headers=auth,
                )
                self.assertEqual(st, 200)
                self.assertEqual(len(db.executed), 2)
                rec = body["data"][0]
                self.assertEqual(list(rec.keys()), list(CAMERA_OBSERVATION_COLUMNS))
                self.assertEqual(rec["observed_at"], "2026-10-22T01:15:30Z")
                self.assertEqual(rec["source_updated_at"], "2026-10-22T01:16:45.25Z")
                self.assertIsInstance(rec["latitude"], float)
                self.assertIsInstance(rec["lane_number"], int)

                # offset >= total (page=3, page_size=50 -> offset=100 == 100) -> 1 SQL (COUNT only!)
                db.executed.clear()
                st, _, body = await _asgi_get(
                    app, "/api/v2/camera/observations",
                    query_string="observed_at_from=2026-10-20&page=3&page_size=50",
                    headers=auth,
                )
                self.assertEqual(st, 200)
                self.assertEqual(len(db.executed), 1)
                self.assertEqual(body["page"], 3)
                self.assertEqual(body["count"], 0)
                self.assertEqual(body["total_records"], 100)
                self.assertEqual(body["total_pages"], 2)
                self.assertFalse(body["has_next"])

                # Error mapping, rollback, and recovery
                for stage, exc, exp_st, exp_code in (
                    ("tx", PoolTimeout("busy"), 503, "DATABASE_BUSY"),
                    ("tx", psycopg.OperationalError("down"), 503, "DATABASE_UNAVAILABLE"),
                    ("tx", PoolNotOpenError("closed"), 503, "DATABASE_UNAVAILABLE"),
                    ("q", psycopg.errors.QueryCanceled("timeout"), 503, "QUERY_TIMEOUT"),
                    ("q", psycopg.ProgrammingError("sql bug"), 500, "INTERNAL_ERROR"),
                    ("q", RuntimeError("generic bug"), 500, "INTERNAL_ERROR"),
                ):
                    db.tx_enter_error = exc if stage == "tx" else None
                    db.query_error = exc if stage == "q" else None
                    st, _, body = await _asgi_get(
                        app, "/api/v2/camera/observations",
                        query_string="observed_at_from=2026-10-20",
                        headers=auth,
                    )
                    self.assertEqual(st, exp_st)
                    self.assertEqual(body["detail"]["code"], exp_code)

                self.assertEqual(db.tx_rolled_back, 3)
                db.tx_enter_error = None
                db.query_error = None
                st, _, _ = await _asgi_get(app, "/api/v2/camera/observations", query_string="observed_at_from=2026-10-20", headers=auth)
                self.assertEqual(st, 200)

        asyncio.run(scenario())

        # Record model rejects NaN float and Ground Truth fields
        bad_nan = _sample_obs()
        bad_nan["speed_kph"] = float("nan")
        with self.assertRaises(ValueError):
            CameraObservationRecord.model_validate(bad_nan)

        bad_gt = _sample_obs()
        bad_gt["vehicle_id"] = "VEH0001"
        with self.assertRaises(ValueError):
            CameraObservationRecord.model_validate(bad_gt)

        self.assertEqual(classify_database_error(RuntimeError("not a conn error")), "INTERNAL_ERROR")

    def test_v2_startup_fails_safely_when_enabled_with_missing_token(self) -> None:
        async def scenario() -> None:
            env = _v2_env()
            env.pop("CAMERA_QUERY_V2_BEARER_TOKEN")
            with patch.dict(os.environ, env, clear=True):
                app = cam_main.create_app(v2_enabled=True, v2_db=FakeCameraV2DB())
                with self.assertRaises(RuntimeError) as ctx:
                    async with app.router.lifespan_context(app):
                        pass
                self.assertIn("CAMERA_QUERY_V2_BEARER_TOKEN", str(ctx.exception))

        asyncio.run(scenario())

    def test_cam_003_extreme_timestamp_boundaries(self) -> None:
        async def scenario() -> None:
            cfg = CameraV2Settings.from_env(_v2_env())
            db = FakeCameraV2DB(rows=[], total_records=0)
            app = cam_main.create_app(v2_enabled=True, v2_settings=cfg, v2_db=db)
            auth = [("Authorization", f"Bearer {V2_TOKEN}")]

            async with app.router.lifespan_context(app):
                # Valid leap date 2024-02-29 succeeds
                st_leap, _, _ = await _asgi_get(
                    app, "/api/v2/camera/observations",
                    query_string="observed_at_from=2024-02-29&observed_at_to=2024-02-29",
                    headers=auth,
                )
                self.assertEqual(st_leap, 200)
                tx_after_valid = db.tx_started

                # Extreme boundaries & invalid timestamps must return 422 (never 500) with 0 SQL
                bad_cases = [
                    ("observed_at_to=9999-12-31", "VALIDATION_ERROR"),
                    ("observed_at_from=0001-01-01", "VALIDATION_ERROR"),
                    (urlencode({"observed_at_from": "0001-01-01T00:00:00+07:00"}), "VALIDATION_ERROR"),
                    (urlencode({"observed_at_to": "9999-12-31T23:59:59-07:00"}), "VALIDATION_ERROR"),
                    ("observed_at_from=2025-02-29", "VALIDATION_ERROR"),  # non-leap year
                    (urlencode({"observed_at_from": "2026-10-22T08:00:00+24:00"}), "VALIDATION_ERROR"),
                    (urlencode({"observed_at_from": "2026-10-22T08:00:00+07:60"}), "VALIDATION_ERROR"),
                    ("observed_at_from=2026-10-22T08:00:00", "VALIDATION_ERROR"),
                    (urlencode({"observed_at_from": "٢٠٢٦-١٠-٢٢"}), "VALIDATION_ERROR"),
                    ("observed_at_from=", "VALIDATION_ERROR"),
                    ("observed_at_to=", "VALIDATION_ERROR"),
                    (f"observed_at_from=2026-10-22{'0' * 5000}", "VALIDATION_ERROR"),
                    ("observed_at_from=22-10-2026", "VALIDATION_ERROR"),
                    (
                        urlencode({"observed_at_from": "2026-10-22T09:00:00+07:00", "observed_at_to": "2026-10-22T01:59:59Z"}),
                        "INVALID_DATE_RANGE",
                    ),
                ]
                for qs, exp_code in bad_cases:
                    st, _, body = await _asgi_get(app, "/api/v2/camera/observations", query_string=qs, headers=auth)
                    self.assertEqual(st, 422, f"qs={qs[:40]} got {st}: {body}")
                    self.assertEqual(body["detail"]["code"], exp_code)

                self.assertEqual(db.tx_started, tx_after_valid)

        asyncio.run(scenario())

    def test_cam_004_microsecond_precision_and_tiebreaker_ordering(self) -> None:
        async def scenario() -> None:
            cfg = CameraV2Settings.from_env(_v2_env())
            # Disposable fixture testing 0, 1, 100000, 999999 microseconds & same-timestamp tie-breaking
            same_ts = datetime(2026, 10, 22, 1, 15, 30, 999999, tzinfo=timezone.utc)
            rows = [
                _sample_obs(
                    observation_id="OBS0000001",
                    observed_at=same_ts,
                    source_updated_at=datetime(2026, 10, 22, 1, 15, 31, 0, tzinfo=timezone.utc),
                ),
                _sample_obs(
                    observation_id="OBS0000002",
                    observed_at=same_ts,
                    source_updated_at=datetime(2026, 10, 22, 1, 15, 31, 1, tzinfo=timezone.utc),
                ),
                _sample_obs(
                    observation_id="OBS0000003",
                    observed_at=datetime(2026, 10, 22, 1, 15, 30, 100000, tzinfo=timezone.utc),
                    source_updated_at=datetime(2026, 10, 22, 1, 15, 31, 100000, tzinfo=timezone.utc),
                ),
                _sample_obs(
                    observation_id="OBS0000004",
                    observed_at=datetime(2026, 10, 22, 1, 15, 30, 1, tzinfo=timezone.utc),
                    source_updated_at=datetime(2026, 10, 22, 1, 15, 31, 999999, tzinfo=timezone.utc),
                ),
            ]
            db = FakeCameraV2DB(rows=rows, total_records=4)
            app = cam_main.create_app(v2_enabled=True, v2_settings=cfg, v2_db=db)
            auth = [("Authorization", f"Bearer {V2_TOKEN}")]

            async with app.router.lifespan_context(app):
                # Equal explicit microsecond bounds (inclusive <=) allowed
                qs = urlencode({
                    "observed_at_from": "2026-10-22T08:15:30.999999+07:00",
                    "observed_at_to": "2026-10-22T01:15:30.999999Z",
                })
                st, _, body = await _asgi_get(app, "/api/v2/camera/observations", query_string=qs, headers=auth)
                self.assertEqual(st, 200)
                select_sql = db.executed[-1][0]
                self.assertIn("observed_at >= %s AND observed_at <= %s", select_sql)
                self.assertIn("ORDER BY observed_at DESC, observation_id ASC", select_sql)

                # Verify microsecond precision preserved without rounding
                self.assertEqual(body["data"][0]["observed_at"], "2026-10-22T01:15:30.999999Z")
                self.assertEqual(body["data"][0]["source_updated_at"], "2026-10-22T01:15:31Z")
                self.assertEqual(body["data"][1]["observation_id"], "OBS0000002")
                self.assertEqual(body["data"][1]["source_updated_at"], "2026-10-22T01:15:31.000001Z")
                self.assertEqual(body["data"][2]["observed_at"], "2026-10-22T01:15:30.1Z")
                self.assertEqual(body["data"][3]["observed_at"], "2026-10-22T01:15:30.000001Z")
                self.assertEqual(body["data"][3]["source_updated_at"], "2026-10-22T01:15:31.999999Z")

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main(verbosity=2)
