"""Opt-in live acceptance tests for Camera Query API v2 hardening, DB failure, and full parity.

Disabled by default; set RUN_CAMERA_V2_ACCEPTANCE_TESTS=1 with isolated test environment
variables to run against the isolated Camera test container (never the main database).
Deferred for full execution in STEP-14.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import psycopg
from psycopg.rows import dict_row

os.environ.setdefault("CAMERA_QUERY_API_KEY", "test-camera-v1-key-1234567890")

TESTS_DIR = Path(__file__).resolve().parents[1]
SERVICE_DIR = Path("/app")
if not (SERVICE_DIR / "main.py").exists():
    SERVICE_DIR = Path(__file__).resolve().parents[2] / "services" / "camera_query_api"

if (TESTS_DIR / "_service_loader.py").exists():
    if str(TESTS_DIR) not in sys.path:
        sys.path.insert(0, str(TESTS_DIR))
    from _service_loader import load_service_modules  # noqa: E402

    _cam_mods = load_service_modules("camera_query_api", service_dir=SERVICE_DIR)
    cam_main = _cam_mods["main"]
    CameraV2Settings = _cam_mods["v2_config"].CameraV2Settings
    CameraV2Database = _cam_mods["v2_database"].CameraV2Database
    classify_database_error = _cam_mods["v2_database"].classify_database_error
else:
    if str(SERVICE_DIR) not in sys.path:
        sys.path.insert(0, str(SERVICE_DIR))
    import main as cam_main  # noqa: E402
    from v2_config import CameraV2Settings  # noqa: E402
    from v2_database import CameraV2Database, classify_database_error  # noqa: E402

RUN_ACCEPTANCE = os.environ.get("RUN_CAMERA_V2_ACCEPTANCE_TESTS") == "1"

EXPECTED_21_FIELDS = (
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

FORBIDDEN_GT_FIELDS = frozenset(
    {
        "person_id",
        "vehicle_id",
        "registered_owner_person_id",
        "trip_id",
        "insurance_record_id",
        "source_row_index",
    }
)


def _http_get(url: str, headers: dict[str, str] | None = None, timeout: float = 30.0) -> tuple[int, dict[str, str], dict]:
    req = Request(url, headers=headers or {}, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, hdrs, json.loads(raw)
    except HTTPError as exc:
        raw = exc.read().decode("utf-8")
        hdrs = {k.lower(): v for k, v in exc.headers.items()}
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {"raw": raw}
        return exc.code, hdrs, body


async def _asgi_get(
    app,
    path: str,
    query_string: str = "",
    headers: list[tuple[str, str]] | None = None,
) -> tuple[int, dict[str, str], dict]:
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or [])]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string.encode("latin-1"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8002),
    }
    sent = False
    status_code = 0
    resp_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    raw = b"".join(body_chunks).decode("utf-8")
    return status_code, resp_headers, json.loads(raw) if raw else {}


def _parse_iso_utc_z(value: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise AssertionError(f"Expected ISO-8601 UTC Z timestamp string, got type={type(value).__name__}")
    return datetime.fromisoformat(value[:-1] + "+00:00").astimezone(timezone.utc)


@unittest.skipUnless(
    RUN_ACCEPTANCE,
    "Set RUN_CAMERA_V2_ACCEPTANCE_TESTS=1 with isolated Camera test env vars to run.",
)
class TestCameraV2LiveAcceptance(unittest.TestCase):
    """Live isolated acceptance suite: v1 side-by-side comparison, DB failures, and 50k parity."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.api_url = os.environ["CAMERA_TEST_API_URL"].rstrip("/")
        cls.v1_key = os.environ["CAMERA_TEST_V1_API_KEY"]
        cls.v2_token = os.environ["CAMERA_TEST_V2_BEARER_TOKEN"]
        cls.pg_host = os.environ.get("CAMERA_TEST_PG_HOST", "127.0.0.1")
        cls.pg_port = int(os.environ.get("CAMERA_TEST_PG_PORT", "5432"))
        cls.pg_db = os.environ.get("CAMERA_TEST_PG_DB", "postgres")
        cls.pg_user = os.environ["CAMERA_TEST_PG_USER"]
        cls.pg_password = os.environ["CAMERA_TEST_PG_PASSWORD"]
        cls.v1_baseline_url = os.environ.get("CAMERA_TEST_V1_BASELINE_URL", "").rstrip("/")
        cls.v1_disabled_url = os.environ.get("CAMERA_TEST_V1_DISABLED_URL", "").rstrip("/")

    def test_01_side_by_side_v1_backward_compatibility(self) -> None:
        """Compare legacy v1 endpoints across baseline, v2=false, and v2=true on identical DB."""
        if not self.v1_baseline_url or not self.v1_disabled_url:
            self.skipTest("Set CAMERA_TEST_V1_BASELINE_URL and CAMERA_TEST_V1_DISABLED_URL to compare.")

        targets = [
            ("baseline_pre05", self.v1_baseline_url),
            ("step05d_v2_disabled", self.v1_disabled_url),
            ("step05d_v2_enabled", self.api_url),
        ]

        for path in ("/api/v2/camera/health", "/api/v2/camera/observations"):
            st_off, _, _ = _http_get(f"{self.v1_disabled_url}{path}")
            self.assertEqual(st_off, 404, f"v2 route {path} leaked when v2=false")

        cases = [
            ("health", "/health", {}),
            ("valid_default", "/api/v1/camera/observations?camera_id=CAM-HN-001", {"X-API-Key": self.v1_key}),
            ("valid_trimmed_cam", "/api/v1/camera/observations?camera_id=%20CAM-HN-001%20&limit=5&offset=2", {"X-API-Key": self.v1_key}),
            ("missing_key", "/api/v1/camera/observations?camera_id=CAM-HN-001", {}),
            ("invalid_key", "/api/v1/camera/observations?camera_id=CAM-HN-001", {"X-API-Key": "wrong-key"}),
            ("missing_cam_id", "/api/v1/camera/observations", {"X-API-Key": self.v1_key}),
            ("blank_cam_id", "/api/v1/camera/observations?camera_id=%20%20", {"X-API-Key": self.v1_key}),
            ("unknown_cam_id", "/api/v1/camera/observations?camera_id=CAM-NO-SUCH-999", {"X-API-Key": self.v1_key}),
            ("date_only_bounds", "/api/v1/camera/observations?camera_id=CAM-HN-001&observed_at_from=2026-10-21&observed_at_to=2026-10-22&limit=10&offset=0", {"X-API-Key": self.v1_key}),
            ("naive_datetime_err", "/api/v1/camera/observations?camera_id=CAM-HN-001&observed_at_from=2026-10-21T08:00:00", {"X-API-Key": self.v1_key}),
            ("tz_datetime_bounds", f"/api/v1/camera/observations?{urlencode({'camera_id': 'CAM-HN-001', 'observed_at_from': '2026-10-21T01:00:00Z', 'observed_at_to': '2026-10-21T05:00:00Z', 'limit': '10'})}", {"X-API-Key": self.v1_key}),
            ("invalid_date", "/api/v1/camera/observations?camera_id=CAM-HN-001&observed_at_from=not-a-date", {"X-API-Key": self.v1_key}),
            ("reversed_range", "/api/v1/camera/observations?camera_id=CAM-HN-001&observed_at_from=2026-10-25&observed_at_to=2026-10-21", {"X-API-Key": self.v1_key}),
            ("limit_1", "/api/v1/camera/observations?camera_id=CAM-HN-001&limit=1&offset=0", {"X-API-Key": self.v1_key}),
            ("limit_100", "/api/v1/camera/observations?camera_id=CAM-HN-001&limit=100&offset=0", {"X-API-Key": self.v1_key}),
            ("limit_0_err", "/api/v1/camera/observations?camera_id=CAM-HN-001&limit=0", {"X-API-Key": self.v1_key}),
            ("limit_101_err", "/api/v1/camera/observations?camera_id=CAM-HN-001&limit=101", {"X-API-Key": self.v1_key}),
            ("offset_neg_err", "/api/v1/camera/observations?camera_id=CAM-HN-001&offset=-1", {"X-API-Key": self.v1_key}),
            ("offset_empty_result", "/api/v1/camera/observations?camera_id=CAM-HN-001&limit=20&offset=999999", {"X-API-Key": self.v1_key}),
            ("unknown_extra_param", "/api/v1/camera/observations?camera_id=CAM-HN-001&limit=3&extra_legacy_param=abc", {"X-API-Key": self.v1_key}),
        ]

        for label, path, hdrs in cases:
            results = []
            for name, base_url in targets:
                st, _, body = _http_get(f"{base_url}{path}", headers=hdrs)
                results.append((name, st, body))

            base_name, base_st, base_body = results[0]
            for name, st, body in results[1:]:
                self.assertEqual(st, base_st, f"v1 status mismatch on case={label}: {base_name}={base_st} vs {name}={st}")
                self.assertEqual(body, base_body, f"v1 payload mismatch on case={label}: {base_name} vs {name}")

    def test_02_real_postgresql_failure_and_recovery(self) -> None:
        """Exercise real PostgreSQL PoolTimeout (HTTP 503), QueryCanceled (57014), startup failure, and recovery."""
        base_env = {
            "CAMERA_QUERY_V2_DB_HOST": self.pg_host,
            "CAMERA_QUERY_V2_DB_PORT": str(self.pg_port),
            "CAMERA_QUERY_V2_DB_NAME": self.pg_db,
            "CAMERA_QUERY_V2_DB_USER": self.pg_user,
            "CAMERA_QUERY_V2_DB_PASSWORD": self.pg_password,
            "CAMERA_QUERY_V2_BEARER_TOKEN": self.v2_token,
            "CAMERA_QUERY_V2_POOL_MIN_SIZE": "1",
            "CAMERA_QUERY_V2_POOL_MAX_SIZE": "2",
            "CAMERA_QUERY_V2_POOL_TIMEOUT": "0.5",
            "CAMERA_QUERY_V2_CONNECT_TIMEOUT": "2",
            "CAMERA_QUERY_V2_STATEMENT_TIMEOUT_MS": "5000",
            "LOG_LEVEL": "INFO",
        }
        settings = CameraV2Settings.from_env(base_env)
        db = CameraV2Database(settings)

        async def run_pool_exhaustion_http() -> None:
            app = cam_main.create_app(v2_enabled=True, v2_settings=settings, v2_db=db)
            auth = [("Authorization", f"Bearer {self.v2_token}")]
            async with app.router.lifespan_context(app):
                with db.connection() as c1, db.connection() as c2:
                    with c1.cursor() as cur1, c2.cursor() as cur2:
                        cur1.execute("SELECT 1")
                        cur2.execute("SELECT 1")
                    st_busy, _, body_busy = await _asgi_get(
                        app,
                        "/api/v2/camera/observations",
                        query_string="observed_at_from=2026-10-20&page=1&page_size=1",
                        headers=auth,
                    )
                    self.assertEqual(st_busy, 503)
                    self.assertEqual(body_busy["detail"]["code"], "DATABASE_BUSY")

                st_ok, _, body_ok = await _asgi_get(
                    app,
                    "/api/v2/camera/observations",
                    query_string="observed_at_from=2026-10-20&page=1&page_size=1",
                    headers=auth,
                )
                self.assertEqual(st_ok, 200)
                self.assertEqual(body_ok["count"], 1)

        asyncio.run(run_pool_exhaustion_http())

        db2 = CameraV2Database(settings)
        db2.open()
        try:
            caught: Exception | None = None
            try:
                with db2.read_only_repeatable_read_transaction() as conn, conn.cursor() as cur:
                    cur.execute("SET LOCAL statement_timeout = '100ms'")
                    cur.execute("SELECT pg_sleep(0.5)")
            except Exception as exc:
                caught = exc

            self.assertIsNotNone(caught)
            self.assertIsInstance(caught, psycopg.errors.QueryCanceled)
            self.assertEqual(getattr(caught, "sqlstate", None), "57014")
            self.assertEqual(classify_database_error(caught), "QUERY_TIMEOUT")

            with db2.read_only_repeatable_read_transaction() as conn, conn.cursor() as cur:
                cur.execute("SHOW statement_timeout")
                row = cur.fetchone()
                self.assertEqual(row["statement_timeout"], "5s")
                cur.execute("SELECT COUNT(*) AS cnt FROM public.camera_observations")
                self.assertEqual(cur.fetchone()["cnt"], 50000)

            drop_exc: Exception | None = None
            with psycopg.connect(
                host=self.pg_host,
                port=self.pg_port,
                dbname=self.pg_db,
                user=self.pg_user,
                password=self.pg_password,
                connect_timeout=2,
            ) as dedicated_conn:
                try:
                    with dedicated_conn.cursor() as cur:
                        cur.execute("SELECT pg_terminate_backend(pg_backend_pid())")
                except Exception as exc:
                    drop_exc = exc
            self.assertIsNotNone(drop_exc)
            self.assertEqual(classify_database_error(drop_exc), "DATABASE_UNAVAILABLE")
        finally:
            db2.close()

        bad_env = dict(base_env)
        bad_env["CAMERA_QUERY_V2_DB_PORT"] = "59999"
        bad_env["CAMERA_QUERY_V2_CONNECT_TIMEOUT"] = "1"
        bad_env["CAMERA_QUERY_V2_POOL_TIMEOUT"] = "1"
        bad_settings = CameraV2Settings.from_env(bad_env)
        bad_db = CameraV2Database(bad_settings)
        t0 = time.monotonic()
        with self.assertRaises(Exception) as ctx:
            bad_db.open()
        self.assertLess(time.monotonic() - t0, 10.0)
        self.assertNotIn(self.pg_password, str(ctx.exception))
        self.assertNotIn(self.v2_token, str(ctx.exception))
        self.assertIsNone(bad_db._pool)

        with psycopg.connect(
            host=self.pg_host,
            port=self.pg_port,
            dbname=self.pg_db,
            user=self.pg_user,
            password=self.pg_password,
            connect_timeout=2,
        ) as check_conn:
            with check_conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM pg_stat_activity "
                    "WHERE usename = %s AND state = 'idle in transaction'",
                    (self.pg_user,),
                )
                self.assertEqual(cur.fetchone()[0], 0)

    def test_03_full_50000_record_api_sql_parity(self) -> None:
        """Verify 100% field-by-field parity across all 50,000 records (500 pages + empty page 501)."""
        t0 = time.monotonic()
        expected_total = 50000
        page_size = 100
        expected_pages = 500
        auth_headers = {"Authorization": f"Bearer {self.v2_token}"}

        independent_sql = (
            "SELECT "
            "observation_id, camera_id, location_code, camera_name, road_name, "
            "province_name, latitude, longitude, observed_at, detected_plate_number, "
            "detected_plate_color, detected_vehicle_type, confidence_score, speed_kph, "
            "lane_number, image_snapshot_path, observation_direction, "
            "camera_location_address, camera_managing_agency, source_updated_at, "
            "plate_crop_image_path "
            "FROM public.camera_observations "
            "WHERE observed_at >= %s AND observed_at < %s "
            "ORDER BY observed_at DESC, observation_id ASC"
        )
        utc_from = datetime(2026, 10, 19, 17, 0, 0, tzinfo=timezone.utc)
        utc_to_exclusive = datetime(2026, 10, 26, 17, 0, 0, tzinfo=timezone.utc)

        seen_ids: set[str] = set()
        total_records_verified = 0
        field_comparisons = 0
        field_mismatches = 0
        order_violations = 0
        prev_sort_key: tuple[datetime, str] | None = None

        with psycopg.connect(
            host=self.pg_host,
            port=self.pg_port,
            dbname=self.pg_db,
            user=self.pg_user,
            password=self.pg_password,
            connect_timeout=5,
            row_factory=dict_row,
        ) as conn:
            conn.read_only = True
            with conn.cursor(name="camera_parity_stream") as cur:
                cur.itersize = page_size
                cur.execute(independent_sql, (utc_from, utc_to_exclusive))

                for page in range(1, expected_pages + 1):
                    url = (
                        f"{self.api_url}/api/v2/camera/observations"
                        f"?observed_at_from=2026-10-20&observed_at_to=2026-10-26"
                        f"&page={page}&page_size={page_size}"
                    )
                    st, _, body = _http_get(url, headers=auth_headers)
                    self.assertEqual(st, 200, f"HTTP {st} on page={page}")
                    self.assertEqual(body["page"], page)
                    self.assertEqual(body["page_size"], page_size)
                    self.assertEqual(body["total_records"], expected_total)
                    self.assertEqual(body["total_pages"], expected_pages)
                    self.assertEqual(body["has_next"], page < expected_pages)

                    api_rows = body["data"]
                    self.assertEqual(body["count"], len(api_rows))
                    self.assertEqual(len(api_rows), page_size)

                    sql_rows = cur.fetchmany(page_size)
                    self.assertEqual(len(sql_rows), page_size)

                    for api_row, sql_row in zip(api_rows, sql_rows, strict=True):
                        api_keys = tuple(api_row.keys())
                        self.assertEqual(set(api_keys), set(EXPECTED_21_FIELDS))
                        self.assertEqual(len(api_keys), 21)
                        self.assertTrue(FORBIDDEN_GT_FIELDS.isdisjoint(api_keys))

                        obs_id = api_row["observation_id"]
                        self.assertNotIn(obs_id, seen_ids)
                        seen_ids.add(obs_id)

                        api_obs_dt = _parse_iso_utc_z(api_row["observed_at"])
                        if prev_sort_key is not None:
                            prev_dt, prev_id = prev_sort_key
                            if api_obs_dt > prev_dt or (api_obs_dt == prev_dt and obs_id <= prev_id):
                                order_violations += 1
                        prev_sort_key = (api_obs_dt, obs_id)

                        for field in EXPECTED_21_FIELDS:
                            field_comparisons += 1
                            api_val = api_row[field]
                            sql_val = sql_row[field]
                            if field in ("observed_at", "source_updated_at"):
                                api_dt = _parse_iso_utc_z(api_val)
                                sql_dt = sql_val.astimezone(timezone.utc)
                                if api_dt != sql_dt:
                                    field_mismatches += 1
                            elif field in ("latitude", "longitude", "confidence_score", "speed_kph"):
                                if not isinstance(api_val, (int, float)) or isinstance(api_val, bool):
                                    field_mismatches += 1
                                elif float(api_val) != float(sql_val):
                                    field_mismatches += 1
                            elif field == "lane_number":
                                if type(api_val) is not int or api_val != int(sql_val):
                                    field_mismatches += 1
                            else:
                                if not isinstance(api_val, str) or api_val != sql_val:
                                    field_mismatches += 1

                        total_records_verified += 1

                self.assertEqual(cur.fetchmany(1), [])

        st_501, _, body_501 = _http_get(
            f"{self.api_url}/api/v2/camera/observations"
            f"?observed_at_from=2026-10-20&observed_at_to=2026-10-26"
            f"&page=501&page_size={page_size}",
            headers=auth_headers,
        )
        self.assertEqual(st_501, 200)
        self.assertEqual(body_501["page"], 501)
        self.assertEqual(body_501["page_size"], page_size)
        self.assertEqual(body_501["count"], 0)
        self.assertEqual(body_501["total_records"], expected_total)
        self.assertEqual(body_501["total_pages"], expected_pages)
        self.assertFalse(body_501["has_next"])
        self.assertEqual(body_501["data"], [])

        duration_s = round(time.monotonic() - t0, 3)
        print(
            json.dumps(
                {
                    "parity_summary": {
                        "total_records_verified": total_records_verified,
                        "unique_observation_ids": len(seen_ids),
                        "total_pages_verified": expected_pages,
                        "fields_per_record": len(EXPECTED_21_FIELDS),
                        "field_comparisons": field_comparisons,
                        "field_mismatches": field_mismatches,
                        "order_violations": order_violations,
                        "page_501_empty_ok": True,
                        "duration_seconds": duration_s,
                    }
                }
            )
        )

        self.assertEqual(total_records_verified, expected_total)
        self.assertEqual(len(seen_ids), expected_total)
        self.assertEqual(field_comparisons, expected_total * 21)
        self.assertEqual(field_mismatches, 0)
        self.assertEqual(order_violations, 0)


if __name__ == "__main__":
    unittest.main()
