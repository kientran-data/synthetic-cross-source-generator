"""Comprehensive unit tests for STEP-04B & STEP-04C BHXH Query API."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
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

import psycopg  # noqa: E402
from psycopg_pool import PoolTimeout  # noqa: E402

from _service_loader import load_service_modules  # noqa: E402

_bhxh_mods = load_service_modules("bhxh_query_api")
Settings = _bhxh_mods["config"].Settings
PoolNotOpenError = _bhxh_mods["database"].PoolNotOpenError
classify_database_error = _bhxh_mods["database"].classify_database_error
create_app = _bhxh_mods["main"].create_app
SOCIAL_INSURANCE_COLUMNS = _bhxh_mods["queries"].SOCIAL_INSURANCE_COLUMNS
build_bhxh_queries = _bhxh_mods["queries"].build_bhxh_queries
SocialInsuranceRecord = _bhxh_mods["schemas"].SocialInsuranceRecord

TEST_TOKEN = "BHXH_Static_Bearer_Token_Unit_Test_0123456789abcdef"


def _sample_record(
    *,
    insurance_number: str = "0012345678",
    insurance_start_date: date = date(2025, 6, 15),
    employer_tax_token: str = "0102030405",
    residence_province: str = "Thành phố Hồ Chí Minh",
    insurance_salary: Decimal = Decimal("15000000.00"),
) -> dict[str, Any]:
    return {
        "insurance_start_date": insurance_start_date,
        "medical_facility_code": "79001",
        "initial_care_facility": "Bệnh viện Nhân dân 115",
        "insurance_agency_name": f"Cơ quan BHXH {residence_province}",
        "full_name": "Nguyễn Văn Mẫu",
        "date_of_birth": date(1990, 2, 14),
        "gender": "Nam",
        "insurance_number": insurance_number,
        "health_insurance_number": "0012345678",
        "ethnicity": "Kinh",
        "residence_commune": "Phường Bến Nghé",
        "residence_province": residence_province,
        "residence_commune_old": "Phường Bến Nghé",
        "residence_district_old": "Quận 1",
        "residence_province_old": "Thành phố Hồ Chí Minh",
        "residence_commune_new": "Phường Bến Nghé",
        "residence_province_new": residence_province,
        "residence_address_old": "10 Lê Lợi, Phường Bến Nghé, Quận 1, Thành phố Hồ Chí Minh",
        "residence_address_new": "10 Lê Lợi, Phường Bến Nghé, Thành phố Hồ Chí Minh",
        "identity_document_number": "079090001234",
        "identity_document_type": "CCCD",
        "nationality": "Việt Nam",
        "insurance_salary": insurance_salary,
        "occupation": "Kỹ sư phần mềm",
        "employer_name": "Công ty TNHH Mẫu",
        "employer_tax_token": employer_tax_token,
    }


def _settings() -> Settings:
    return Settings.from_env(
        {
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": "5432",
            "POSTGRES_DB": "postgres",
            "POSTGRES_USER": "bhxh_query_ro",
            "POSTGRES_PASSWORD": "UnitTestDbPassword_Secret!",
            "BHXH_API_BEARER_TOKEN": TEST_TOKEN,
        }
    )


async def _asgi_request(
    app: Any,
    path: str,
    *,
    query_string: str = "",
    headers: list[tuple[str, str]] | None = None,
) -> tuple[int, dict[str, str], dict[str, Any]]:
    status_code = 0
    resp_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []
    sent_request = False

    async def receive() -> dict[str, Any]:
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body", b""))

    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or [])
    ]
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
        "server": ("127.0.0.1", 8005),
    }
    await app(scope, receive, send)
    payload = json.loads(b"".join(body_chunks).decode("utf-8"))
    return status_code, resp_headers, payload


class RecordingCursor:
    def __init__(self, db: FakeQueryDatabase) -> None:
        self._db = db
        self._last_rows: list[dict[str, Any]] = []
        self._last_one: dict[str, Any] | None = None

    def __enter__(self) -> RecordingCursor:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def execute(self, sql: str, params: list[Any] | None = None) -> None:
        self._db.executed.append((sql, list(params or [])))
        if self._db.query_error is not None:
            raise self._db.query_error
        if sql.startswith("SELECT COUNT(*)"):
            self._last_one = {"total_records": self._db.total_records}
            self._last_rows = []
        else:
            self._last_one = None
            self._last_rows = list(self._db.rows)

    def fetchone(self) -> dict[str, Any] | None:
        return self._last_one

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._last_rows)


class RecordingConnection:
    def __init__(self, db: FakeQueryDatabase) -> None:
        self._db = db

    def cursor(self) -> RecordingCursor:
        return RecordingCursor(self._db)


class FakeQueryDatabase:
    """Test double recording SQL statements, transactions, rollbacks, and pool releases."""

    def __init__(self, rows: list[dict[str, Any]] | None = None, total_records: int | None = None) -> None:
        self.rows = rows if rows is not None else [_sample_record()]
        self.total_records = len(self.rows) if total_records is None else total_records
        self.executed: list[tuple[str, list[Any]]] = []
        self.tx_started = 0
        self.tx_committed = 0
        self.tx_rolled_back = 0
        self.tx_released = 0
        self.tx_enter_error: Exception | None = None
        self.query_error: Exception | None = None

    def open(self) -> None:
        return None

    def close(self) -> None:
        return None

    def check_connection(self) -> None:
        return None

    def check_schema_accessible(self) -> None:
        return None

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


class TestSQLConstructionAndClassification(unittest.TestCase):
    def test_build_queries_uses_explicit_26_columns_and_deterministic_order(self) -> None:
        count_sql, count_params, select_sql, select_params = build_bhxh_queries(
            from_date=date(2025, 1, 1),
            to_date=date(2026, 9, 30),
            province="Thành phố Hồ Chí Minh",
            page=2,
            page_size=50,
        )
        self.assertEqual(len(SOCIAL_INSURANCE_COLUMNS), 26)
        self.assertNotIn("SELECT *", select_sql)
        self.assertIn("ORDER BY insurance_start_date DESC, insurance_number ASC, employer_tax_token ASC", select_sql)
        self.assertEqual(
            count_sql,
            "SELECT COUNT(*) AS total_records FROM public.social_insurance "
            "WHERE insurance_start_date >= %s AND insurance_start_date <= %s AND residence_province = %s",
        )
        self.assertEqual(count_params, [date(2025, 1, 1), date(2026, 9, 30), "Thành phố Hồ Chí Minh"])
        self.assertEqual(select_params, [date(2025, 1, 1), date(2026, 9, 30), "Thành phố Hồ Chí Minh", 50, 50])

    def test_error_classification_distinguishes_runtime_and_sql_errors(self) -> None:
        self.assertEqual(classify_database_error(PoolTimeout("busy")), "DATABASE_BUSY")
        self.assertEqual(classify_database_error(psycopg.errors.QueryCanceled("timeout")), "QUERY_TIMEOUT")
        self.assertEqual(classify_database_error(psycopg.OperationalError("down")), "DATABASE_UNAVAILABLE")
        self.assertEqual(classify_database_error(PoolNotOpenError("closed")), "DATABASE_UNAVAILABLE")
        self.assertEqual(classify_database_error(psycopg.ProgrammingError("sql bug")), "INTERNAL_ERROR")
        self.assertEqual(classify_database_error(RuntimeError("generic bug")), "INTERNAL_ERROR")


class TestAuthentication(unittest.TestCase):
    def test_auth_success_and_all_failure_modes(self) -> None:
        async def scenario() -> None:
            db = FakeQueryDatabase()
            app = create_app(settings=_settings(), db=db)

            async with app.router.lifespan_context(app):
                qs = urlencode({"province": "Thành phố Hồ Chí Minh"})

                # Valid Bearer token
                st, _, body = await _asgi_request(
                    app, "/api/v1/bhxh", query_string=qs,
                    headers=[("Authorization", f"Bearer {TEST_TOKEN}")],
                )
                self.assertEqual(st, 200)
                self.assertEqual(body["count"], 1)
                self.assertEqual(db.tx_started, 1)

                # All unauthorized cases must return 401 with WWW-Authenticate: Bearer and NOT hit DB
                bad_headers_cases: list[list[tuple[str, str]]] = [
                    [],
                    [("Authorization", "Bearer wrong-token-value")],
                    [("Authorization", "MalformedHeaderWithoutSpace")],
                    [("Authorization", f"Basic {TEST_TOKEN}")],
                    [("Authorization", f"Bearer  {TEST_TOKEN}")],
                    [("Authorization", f"Bearer {TEST_TOKEN}"), ("Authorization", f"Bearer {TEST_TOKEN}")],
                    [("X-API-Key", TEST_TOKEN)],
                ]
                for hdrs in bad_headers_cases:
                    st, rh, body = await _asgi_request(app, "/api/v1/bhxh", query_string=qs, headers=hdrs)
                    self.assertEqual(st, 401, f"Expected 401 for headers={hdrs}")
                    self.assertEqual(rh.get("www-authenticate"), "Bearer")
                    self.assertEqual(body["detail"]["code"], "UNAUTHORIZED")
                    self.assertNotIn(TEST_TOKEN, json.dumps(body))

                # Unauthenticated with invalid query param still returns 401 before validation/DB
                st, _, body = await _asgi_request(app, "/api/v1/bhxh", query_string="page=abc")
                self.assertEqual(st, 401)
                self.assertEqual(body["detail"]["code"], "UNAUTHORIZED")

                # Unauthorized requests executed zero additional business SQL queries
                self.assertEqual(db.tx_started, 1)

                # /live and /health remain unauthenticated
                st_live, _, _ = await _asgi_request(app, "/live")
                st_health, _, _ = await _asgi_request(app, "/health")
                self.assertEqual(st_live, 200)
                self.assertEqual(st_health, 200)

        asyncio.run(scenario())

    def test_startup_fails_cleanly_when_bearer_token_missing_or_invalid(self) -> None:
        async def run_with_env(env_map: dict[str, str]) -> None:
            with patch.dict(os.environ, env_map, clear=True):
                app = create_app(db=FakeQueryDatabase())
                with self.assertRaises(RuntimeError) as ctx:
                    async with app.router.lifespan_context(app):
                        pass
                self.assertIn("BHXH_API_BEARER_TOKEN", str(ctx.exception))

        base_env = {
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_DB": "postgres",
            "POSTGRES_USER": "bhxh_query_ro",
            "POSTGRES_PASSWORD": "UnitTestDbPassword_Secret!",
        }
        asyncio.run(run_with_env(dict(base_env)))
        asyncio.run(run_with_env({**base_env, "BHXH_API_BEARER_TOKEN": "short"}))


class TestFilteringValidationAndSQLInjection(unittest.TestCase):
    def test_valid_filters_and_sql_injection_binding(self) -> None:
        async def scenario() -> None:
            db = FakeQueryDatabase(rows=[_sample_record()], total_records=1)
            app = create_app(settings=_settings(), db=db)
            auth = [("Authorization", f"Bearer {TEST_TOKEN}")]

            async with app.router.lifespan_context(app):
                # from_date only
                st, _, _ = await _asgi_request(app, "/api/v1/bhxh", query_string="from_date=2025-01-01", headers=auth)
                self.assertEqual(st, 200)
                # to_date only
                st, _, _ = await _asgi_request(app, "/api/v1/bhxh", query_string="to_date=2026-09-30", headers=auth)
                self.assertEqual(st, 200)
                # equal boundary dates
                st, _, _ = await _asgi_request(app, "/api/v1/bhxh", query_string="from_date=2025-01-01&to_date=2025-01-01", headers=auth)
                self.assertEqual(st, 200)
                # province with surrounding spaces trimmed + Vietnamese Unicode preserved
                st, _, _ = await _asgi_request(
                    app, "/api/v1/bhxh",
                    query_string=urlencode({"province": "  Thành phố Hồ Chí Minh  "}),
                    headers=auth,
                )
                self.assertEqual(st, 200)
                last_select_sql, last_select_params = db.executed[-1]
                self.assertIn("residence_province = %s", last_select_sql)
                self.assertNotIn("LIKE", last_select_sql.upper())
                self.assertNotIn("LOWER(", last_select_sql.upper())
                self.assertEqual(last_select_params[0], "Thành phố Hồ Chí Minh")

                # Harmless SQL injection string passed strictly as bound parameter
                sqli = "' OR '1'='1; --"
                db.rows = []
                db.total_records = 0
                st, _, body = await _asgi_request(
                    app, "/api/v1/bhxh",
                    query_string=urlencode({"province": sqli}),
                    headers=auth,
                )
                self.assertEqual(st, 200)
                self.assertEqual(body["total_records"], 0)
                self.assertEqual(body["total_pages"], 0)
                self.assertEqual(body["data"], [])
                sqli_sql, sqli_params = db.executed[-1]
                self.assertNotIn(sqli, sqli_sql)
                self.assertEqual(sqli_params[0], sqli)

        asyncio.run(scenario())

    def test_invalid_inputs_return_exact_sanitized_codes(self) -> None:
        async def scenario() -> None:
            db = FakeQueryDatabase()
            app = create_app(settings=_settings(), db=db)
            auth = [("Authorization", f"Bearer {TEST_TOKEN}")]

            async with app.router.lifespan_context(app):
                cases = [
                    ("", 400, "FILTER_REQUIRED"),
                    ("page=1&page_size=50", 400, "FILTER_REQUIRED"),
                    ("from_date=", 422, "VALIDATION_ERROR"),
                    ("from_date=2025-02-30", 422, "VALIDATION_ERROR"),
                    ("from_date=2025-01-01T00:00:00", 422, "VALIDATION_ERROR"),
                    ("from_date=01-01-2025", 422, "VALIDATION_ERROR"),
                    ("to_date=invalid", 422, "VALIDATION_ERROR"),
                    ("from_date=2026-01-01&to_date=2025-01-01", 422, "INVALID_DATE_RANGE"),
                    ("province=", 422, "VALIDATION_ERROR"),
                    ("province=%20%20%20", 422, "VALIDATION_ERROR"),
                    (urlencode({"province": "A" * 129}), 422, "VALIDATION_ERROR"),
                    ("province=Hanoi%00Injected", 422, "VALIDATION_ERROR"),
                    ("province=Hanoi%0aNewline", 422, "VALIDATION_ERROR"),
                    ("province=Hanoi&unknown_param=secret_val", 422, "VALIDATION_ERROR"),
                    ("province=Hanoi&token=should_not_echo", 422, "VALIDATION_ERROR"),
                    ("province=Hanoi&province=HCM", 422, "VALIDATION_ERROR"),
                    ("from_date=2025-01-01&page=1&page=2", 422, "VALIDATION_ERROR"),
                    ("from_date=2025-01-01&page=0", 422, "VALIDATION_ERROR"),
                    ("from_date=2025-01-01&page=-3", 422, "VALIDATION_ERROR"),
                    ("from_date=2025-01-01&page=abc", 422, "VALIDATION_ERROR"),
                    ("from_date=2025-01-01&page=100000000000000000000", 422, "VALIDATION_ERROR"),
                    ("from_date=2025-01-01&page_size=0", 422, "VALIDATION_ERROR"),
                    ("from_date=2025-01-01&page_size=101", 422, "VALIDATION_ERROR"),
                ]
                for qs, exp_status, exp_code in cases:
                    st, _, body = await _asgi_request(app, "/api/v1/bhxh", query_string=qs, headers=auth)
                    self.assertEqual(st, exp_status, f"qs={qs} got {st}: {body}")
                    self.assertEqual(body["detail"]["code"], exp_code, f"qs={qs} got {body}")
                    self.assertNotIn("secret_val", json.dumps(body))
                    self.assertNotIn("should_not_echo", json.dumps(body))

                # None of the invalid requests should hit the database
                self.assertEqual(db.tx_started, 0)

        asyncio.run(scenario())


class TestPaginationContractAndErrorHandling(unittest.TestCase):
    def test_pagination_math_and_same_transaction_count_select(self) -> None:
        async def scenario() -> None:
            auth = [("Authorization", f"Bearer {TEST_TOKEN}")]

            # Page 1 of 339 (page_size=50 -> 7 pages, has_next=True)
            db = FakeQueryDatabase(rows=[_sample_record(insurance_number=f"0000000{i:03d}") for i in range(50)], total_records=339)
            app = create_app(settings=_settings(), db=db)
            async with app.router.lifespan_context(app):
                st, _, body = await _asgi_request(
                    app, "/api/v1/bhxh",
                    query_string="from_date=2025-01-01&to_date=2026-09-30&page=1&page_size=50",
                    headers=auth,
                )
                self.assertEqual(st, 200)
                self.assertEqual(body["page"], 1)
                self.assertEqual(body["page_size"], 50)
                self.assertEqual(body["count"], 50)
                self.assertEqual(body["total_records"], 339)
                self.assertEqual(body["total_pages"], 7)
                self.assertTrue(body["has_next"])
                # Exactly 1 transaction executing 2 statements (COUNT then SELECT)
                self.assertEqual(db.tx_started, 1)
                self.assertEqual(db.tx_committed, 1)
                self.assertEqual(db.tx_released, 1)
                self.assertEqual(len(db.executed), 2)

                # Page 8 beyond last page -> HTTP 200 with empty data, page preserved, has_next=False
                db.rows = []
                st, _, body = await _asgi_request(
                    app, "/api/v1/bhxh",
                    query_string="from_date=2025-01-01&to_date=2026-09-30&page=8&page_size=50",
                    headers=auth,
                )
                self.assertEqual(st, 200)
                self.assertEqual(body["page"], 8)
                self.assertEqual(body["count"], 0)
                self.assertEqual(body["total_records"], 339)
                self.assertEqual(body["total_pages"], 7)
                self.assertFalse(body["has_next"])
                self.assertEqual(body["data"], [])

        asyncio.run(scenario())

    def test_error_handling_rollback_and_recovery(self) -> None:
        async def scenario() -> None:
            db = FakeQueryDatabase()
            app = create_app(settings=_settings(), db=db)
            auth = [("Authorization", f"Bearer {TEST_TOKEN}")]
            qs = "from_date=2025-01-01"

            async with app.router.lifespan_context(app):
                error_cases: list[tuple[str, Exception, int, str]] = [
                    ("tx_enter", PoolTimeout("pool exhausted secret_detail"), 503, "DATABASE_BUSY"),
                    ("tx_enter", psycopg.OperationalError("connection refused secret_dsn"), 503, "DATABASE_UNAVAILABLE"),
                    ("query", psycopg.errors.QueryCanceled("canceling statement due to statement timeout"), 503, "QUERY_TIMEOUT"),
                    ("query", psycopg.ProgrammingError("SELECT bad_col FROM secret_table"), 500, "INTERNAL_ERROR"),
                    ("query", RuntimeError("unexpected internal failure"), 500, "INTERNAL_ERROR"),
                ]
                for stage, exc, exp_status, exp_code in error_cases:
                    db.tx_enter_error = exc if stage == "tx_enter" else None
                    db.query_error = exc if stage == "query" else None
                    st, _, body = await _asgi_request(app, "/api/v1/bhxh", query_string=qs, headers=auth)
                    self.assertEqual(st, exp_status)
                    self.assertEqual(body["detail"]["code"], exp_code)
                    dumped = json.dumps(body)
                    self.assertNotIn("secret_detail", dumped)
                    self.assertNotIn("secret_dsn", dumped)
                    self.assertNotIn("secret_table", dumped)
                    self.assertNotIn("UnitTestDbPassword_Secret!", dumped)

                # All 3 query-stage failures triggered rollback & connection release
                self.assertEqual(db.tx_rolled_back, 3)
                self.assertEqual(db.tx_released, 3)

                # Subsequent valid request recovers cleanly
                db.tx_enter_error = None
                db.query_error = None
                st, _, body = await _asgi_request(app, "/api/v1/bhxh", query_string=qs, headers=auth)
                self.assertEqual(st, 200)
                self.assertEqual(body["count"], 1)

        asyncio.run(scenario())

    def test_record_serialization_and_no_extra_fields(self) -> None:
        rec = SocialInsuranceRecord.model_validate(_sample_record(insurance_salary=Decimal("15000000")))
        dumped = rec.model_dump()
        self.assertEqual(list(dumped.keys()), list(SOCIAL_INSURANCE_COLUMNS))
        self.assertEqual(dumped["insurance_number"], "0012345678")
        self.assertEqual(dumped["insurance_start_date"], "2025-06-15")
        self.assertEqual(dumped["insurance_salary"], "15000000.00")

        # Reject binary float for monetary salary
        with self.assertRaises(ValueError):
            SocialInsuranceRecord.model_validate(_sample_record(insurance_salary=15000000.0))  # type: ignore[arg-type]

        # Reject forbidden Ground Truth extra column
        bad = _sample_record()
        bad["person_id"] = "P000001"
        with self.assertRaises(ValueError):
            SocialInsuranceRecord.model_validate(bad)


class TestStep04DHardening(unittest.TestCase):
    def test_bhxh_001_strict_integer_validation_edge_cases(self) -> None:
        async def scenario() -> None:
            db = FakeQueryDatabase(rows=[_sample_record()], total_records=1)
            app = create_app(settings=_settings(), db=db)
            auth = [("Authorization", f"Bearer {TEST_TOKEN}")]

            async with app.router.lifespan_context(app):
                # Valid page=1 succeeds
                st_ok, _, body_ok = await _asgi_request(
                    app, "/api/v1/bhxh",
                    query_string="from_date=2025-01-01&page=1",
                    headers=auth,
                )
                self.assertEqual(st_ok, 200)
                self.assertEqual(body_ok["page"], 1)
                tx_after_valid = db.tx_started

                # All invalid/extreme integer forms must return 422 VALIDATION_ERROR without hitting DB
                invalid_pages = [
                    "0",
                    "-1",
                    "1.5",
                    "1e5",
                    "",
                    "١",
                    "１２",
                    "9" * 100,
                    "9" * 5000,
                    "999999999999999999",  # offset with page_size=50 exceeds PostgreSQL BIGINT
                ]
                for bad_page in invalid_pages:
                    qs = urlencode({"from_date": "2025-01-01", "page": bad_page, "page_size": "50"})
                    st, _, body = await _asgi_request(app, "/api/v1/bhxh", query_string=qs, headers=auth)
                    self.assertEqual(st, 422, f"page={bad_page[:20]} got {st}: {body}")
                    self.assertEqual(body["detail"]["code"], "VALIDATION_ERROR")
                    if len(bad_page) >= 5:
                        self.assertNotIn(bad_page[:20], json.dumps(body))

                # Rejected requests must not execute any business SQL
                self.assertEqual(db.tx_started, tx_after_valid)

        asyncio.run(scenario())

    def test_bhxh_002_003_bearer_auth_hardening(self) -> None:
        async def scenario() -> None:
            db = FakeQueryDatabase(rows=[_sample_record()], total_records=1)
            app = create_app(settings=_settings(), db=db)
            qs = urlencode({"province": "Thành phố Hồ Chí Minh"})

            async with app.router.lifespan_context(app):
                # Case-insensitive scheme accepted: Bearer, bearer, BEARER
                for scheme in ("Bearer", "bearer", "BEARER"):
                    st, _, body = await _asgi_request(
                        app, "/api/v1/bhxh", query_string=qs,
                        headers=[("Authorization", f"{scheme} {TEST_TOKEN}")],
                    )
                    self.assertEqual(st, 200, f"scheme={scheme} should succeed")
                    self.assertEqual(body["count"], 1)

                tx_before_rejects = db.tx_started

                # Case-sensitive token mismatch, invalid characters, and Unicode token rejected
                invalid_auth_headers = [
                    [("Authorization", f"Bearer {TEST_TOKEN.swapcase()}")],
                    [("Authorization", f"Bearer {TEST_TOKEN}!")],
                    [("Authorization", "Bearer " + "A" * 30 + "é")],
                    [("Authorization", f"Digest {TEST_TOKEN}")],
                    [("Authorization", f"bearer {TEST_TOKEN}"), ("Authorization", f"Bearer {TEST_TOKEN}")],
                    [],
                ]
                for hdrs in invalid_auth_headers:
                    # Encode Unicode header test safely using utf-8 scope helper fallback if needed
                    try:
                        st, rh, body = await _asgi_request(app, "/api/v1/bhxh", query_string=qs, headers=hdrs)
                    except UnicodeEncodeError:
                        # Latin-1 cannot encode non-ISO-8859-1; é (0xe9) is valid latin-1 so all above run
                        self.fail("Unexpected UnicodeEncodeError for latin-1 test header")
                    self.assertEqual(st, 401)
                    self.assertEqual(rh.get("www-authenticate"), "Bearer")
                    self.assertEqual(body["detail"]["code"], "UNAUTHORIZED")

                # Zero business SQL executed on rejected auth requests
                self.assertEqual(db.tx_started, tx_before_rejects)

        asyncio.run(scenario())

        # Startup rejects Unicode and unsupported ASCII chars in configured token
        base_env = {
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_DB": "postgres",
            "POSTGRES_USER": "bhxh_query_ro",
            "POSTGRES_PASSWORD": "UnitTestDbPassword_Secret!",
        }
        for bad_tok in ("A" * 30 + "TiếngViệt", "A" * 30 + "!@#$", "A" * 20 + " " + "B" * 20):
            with self.assertRaises(ValueError):
                Settings.from_env({**base_env, "BHXH_API_BEARER_TOKEN": bad_tok})

    def test_bhxh_004_large_offset_skips_select_query(self) -> None:
        async def scenario() -> None:
            auth = [("Authorization", f"Bearer {TEST_TOKEN}")]

            # 1. Empty dataset (total=0, offset=0 >= 0) -> COUNT only (1 SQL)
            db_empty = FakeQueryDatabase(rows=[], total_records=0)
            app_empty = create_app(settings=_settings(), db=db_empty)
            async with app_empty.router.lifespan_context(app_empty):
                st, _, body = await _asgi_request(
                    app_empty, "/api/v1/bhxh",
                    query_string="from_date=2025-01-01&page=1&page_size=50",
                    headers=auth,
                )
                self.assertEqual(st, 200)
                self.assertEqual(body["total_records"], 0)
                self.assertEqual(body["total_pages"], 0)
                self.assertEqual(body["count"], 0)
                self.assertFalse(body["has_next"])
                self.assertEqual(len(db_empty.executed), 1)
                self.assertEqual(db_empty.tx_committed, 1)
                self.assertEqual(db_empty.tx_released, 1)

            # 2. Non-empty dataset: verify exact SQL count for offset < total vs offset == total vs offset > total
            db = FakeQueryDatabase(rows=[_sample_record()], total_records=100)
            app = create_app(settings=_settings(), db=db)
            async with app.router.lifespan_context(app):
                # First page: offset=0 < 100 -> 2 SQL (COUNT + SELECT)
                db.executed.clear()
                st, _, _ = await _asgi_request(app, "/api/v1/bhxh", query_string="from_date=2025-01-01&page=1&page_size=50", headers=auth)
                self.assertEqual(st, 200)
                self.assertEqual(len(db.executed), 2)

                # Last page: offset=50 < 100 -> 2 SQL (COUNT + SELECT)
                db.executed.clear()
                st, _, _ = await _asgi_request(app, "/api/v1/bhxh", query_string="from_date=2025-01-01&page=2&page_size=50", headers=auth)
                self.assertEqual(st, 200)
                self.assertEqual(len(db.executed), 2)

                # Offset == total_records (page=3, page_size=50 -> offset=100 == 100) -> 1 SQL (COUNT only!)
                db.executed.clear()
                st, _, body = await _asgi_request(app, "/api/v1/bhxh", query_string="from_date=2025-01-01&page=3&page_size=50", headers=auth)
                self.assertEqual(st, 200)
                self.assertEqual(body["page"], 3)
                self.assertEqual(body["page_size"], 50)
                self.assertEqual(body["count"], 0)
                self.assertEqual(body["total_records"], 100)
                self.assertEqual(body["total_pages"], 2)
                self.assertFalse(body["has_next"])
                self.assertEqual(body["data"], [])
                self.assertEqual(len(db.executed), 1)

                # Very large valid page (page=1000000, page_size=50 -> offset=49999950 >= 100) -> 1 SQL (COUNT only!)
                db.executed.clear()
                st, _, body = await _asgi_request(app, "/api/v1/bhxh", query_string="from_date=2025-01-01&page=1000000&page_size=50", headers=auth)
                self.assertEqual(st, 200)
                self.assertEqual(body["page"], 1000000)
                self.assertEqual(body["count"], 0)
                self.assertEqual(body["data"], [])
                self.assertEqual(len(db.executed), 1)
                self.assertEqual(db.tx_committed, 4)
                self.assertEqual(db.tx_released, 4)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main(verbosity=2)
