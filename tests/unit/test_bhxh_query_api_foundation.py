"""Unit tests for BHXH Query API foundation (STEP-04A regression)."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
import json
import pathlib
import sys
from typing import Any
import unittest

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import psycopg  # noqa: E402

from _service_loader import load_service_modules  # noqa: E402

_bhxh_mods = load_service_modules("bhxh_query_api")
Settings = _bhxh_mods["config"].Settings
Database = _bhxh_mods["database"].Database
create_app = _bhxh_mods["main"].create_app

TEST_BEARER_TOKEN = "T" * 36 + "_unit_test_token_0123456789"


def _valid_env(**overrides: str) -> dict[str, str]:
    base = {
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5432",
        "POSTGRES_DB": "postgres",
        "POSTGRES_USER": "bhxh_readonly_test",
        "POSTGRES_PASSWORD": "S3cret-UnitTest-Password-Value!",
        "BHXH_API_BEARER_TOKEN": TEST_BEARER_TOKEN,
        "DB_POOL_MIN_SIZE": "2",
        "DB_POOL_MAX_SIZE": "10",
        "DB_POOL_TIMEOUT": "5",
        "DB_CONNECT_TIMEOUT": "5",
        "DB_STATEMENT_TIMEOUT_MS": "5000",
        "LOG_LEVEL": "INFO",
    }
    base.update(overrides)
    return base


async def _asgi_get(app: Any, path: str) -> tuple[int, dict[str, Any]]:
    """Invoke a GET route directly against an ASGI app without external HTTP clients."""
    status_code = 0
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
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body", b""))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 0),
        "server": ("127.0.0.1", 8005),
    }
    await app(scope, receive, send)
    payload = json.loads(b"".join(body_chunks).decode("utf-8"))
    return status_code, payload


class FakeDatabase:
    """In-memory database double for deterministic lifecycle and health tests."""

    def __init__(self) -> None:
        self.opened = False
        self.closed = False
        self.fail_open = False
        self.fail_connectivity = False
        self.fail_schema = False
        self.fail_schema_with_conn_drop = False
        self.connectivity_calls = 0
        self.schema_calls = 0

    def open(self) -> None:
        if self.fail_open:
            raise psycopg.OperationalError("simulated connection failure")
        self.opened = True
        self.closed = False

    def close(self) -> None:
        self.closed = True
        self.opened = False

    def check_connection(self) -> None:
        self.connectivity_calls += 1
        if self.fail_connectivity:
            raise psycopg.OperationalError("simulated database unreachable")

    def check_schema_accessible(self) -> None:
        self.schema_calls += 1
        if self.fail_schema_with_conn_drop:
            raise psycopg.OperationalError("simulated connection drop")
        if self.fail_schema:
            raise psycopg.errors.UndefinedTable("simulated missing table")

    @contextmanager
    def read_only_repeatable_read_transaction(self):
        raise AssertionError("Business query transaction must not run in foundation tests")
        yield  # pragma: no cover


class FakePool:
    """Minimal pool double verifying acquire/release balance."""

    def __init__(self) -> None:
        self.closed = False
        self.checked_out = 0
        self.returned = 0

    @contextmanager
    def connection(self, timeout: float | None = None):
        self.checked_out += 1
        try:
            yield object()
        finally:
            self.returned += 1

    def close(self) -> None:
        self.closed = True

    def get_stats(self) -> dict[str, int]:
        in_use = self.checked_out - self.returned
        return {"pool_size": 2, "pool_available": 2 - in_use, "requests_waiting": 0}


class TestSettings(unittest.TestCase):
    def test_valid_config_loads_with_defaults(self) -> None:
        env = {
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_DB": "postgres",
            "POSTGRES_USER": "bhxh_ro",
            "POSTGRES_PASSWORD": "TopSecretPassword123",
            "BHXH_API_BEARER_TOKEN": TEST_BEARER_TOKEN,
        }
        cfg = Settings.from_env(env)
        self.assertEqual(cfg.postgres_host, "127.0.0.1")
        self.assertEqual(cfg.postgres_port, 5432)
        self.assertEqual(cfg.db_pool_min_size, 2)
        self.assertEqual(cfg.db_pool_max_size, 10)
        self.assertEqual(cfg.db_pool_timeout, 5.0)
        self.assertEqual(cfg.db_connect_timeout, 5)
        self.assertEqual(cfg.db_statement_timeout_ms, 5000)
        self.assertEqual(cfg.log_level, "INFO")

    def test_missing_required_config_fails(self) -> None:
        for missing_key in (
            "POSTGRES_HOST",
            "POSTGRES_DB",
            "POSTGRES_USER",
            "POSTGRES_PASSWORD",
            "BHXH_API_BEARER_TOKEN",
        ):
            env = _valid_env()
            env.pop(missing_key)
            with self.assertRaises(ValueError):
                Settings.from_env(env)

            env_blank = _valid_env(**{missing_key: "   "})
            with self.assertRaises(ValueError):
                Settings.from_env(env_blank)

    def test_invalid_pool_port_timeout_and_log_level_fail(self) -> None:
        invalid_cases = [
            {"DB_POOL_MIN_SIZE": "0"},
            {"DB_POOL_MAX_SIZE": "0"},
            {"DB_POOL_MIN_SIZE": "8", "DB_POOL_MAX_SIZE": "4"},
            {"POSTGRES_PORT": "0"},
            {"POSTGRES_PORT": "70000"},
            {"POSTGRES_PORT": "abc"},
            {"DB_POOL_TIMEOUT": "0"},
            {"DB_POOL_TIMEOUT": "-1"},
            {"DB_POOL_TIMEOUT": "nan"},
            {"DB_CONNECT_TIMEOUT": "0"},
            {"DB_STATEMENT_TIMEOUT_MS": "0"},
            {"LOG_LEVEL": "VERBOSE"},
            {"BHXH_API_BEARER_TOKEN": "too_short_token"},
            {"BHXH_API_BEARER_TOKEN": "A" * 20 + " " + "B" * 20},
            {"BHXH_API_BEARER_TOKEN": "A" * 20 + "\n" + "B" * 20},
            {"BHXH_API_BEARER_TOKEN": "A" * 30 + "TiếngViệt"},
            {"BHXH_API_BEARER_TOKEN": "A" * 30 + "!@#$"},
        ]
        for overrides in invalid_cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    Settings.from_env(_valid_env(**overrides))

    def test_password_not_exposed_in_repr_str_or_summary(self) -> None:
        secret = "Ultra-Secret-Pass-987654!"
        token = "Ultra-Secret-Bearer-Token-9876543210_abc"
        cfg = Settings.from_env(
            _valid_env(POSTGRES_PASSWORD=secret, BHXH_API_BEARER_TOKEN=token)
        )
        for text in (repr(cfg), str(cfg), str(cfg.safe_summary())):
            self.assertNotIn(secret, text)
            self.assertNotIn(token, text)
        self.assertIn("postgres_password='***'", repr(cfg))
        self.assertIn("bhxh_api_bearer_token='***'", repr(cfg))

    def test_psycopg_kwargs_avoid_dsn_interpolation(self) -> None:
        secret = "Pass@With:Special/Chars?#"
        cfg = Settings.from_env(_valid_env(POSTGRES_PASSWORD=secret))
        kwargs = cfg.psycopg_connection_kwargs()
        self.assertEqual(kwargs["password"], secret)
        self.assertEqual(kwargs["host"], "127.0.0.1")
        self.assertIn("default_transaction_read_only=on", kwargs["options"])
        self.assertIn("statement_timeout=5000", kwargs["options"])


class TestDatabasePoolLifecycle(unittest.TestCase):
    def test_connection_context_manager_returns_connection_on_success_and_error(self) -> None:
        cfg = Settings.from_env(_valid_env())
        db = Database(cfg)
        fake_pool = FakePool()
        db._pool = fake_pool  # type: ignore[assignment]

        with db.connection() as conn:
            self.assertIsNotNone(conn)
        self.assertEqual(fake_pool.checked_out, 1)
        self.assertEqual(fake_pool.returned, 1)

        with self.assertRaises(ValueError):
            with db.connection():
                raise ValueError("simulated caller error")
        self.assertEqual(fake_pool.checked_out, 2)
        self.assertEqual(fake_pool.returned, 2)

        db.close()
        self.assertTrue(fake_pool.closed)
        self.assertFalse(db.is_open)


class TestAppLifecycleAndHealthEndpoints(unittest.TestCase):
    def test_live_health_and_shutdown_close_pool(self) -> None:
        async def scenario() -> None:
            cfg = Settings.from_env(_valid_env())
            fake_db = FakeDatabase()
            app = create_app(settings=cfg, db=fake_db)

            async with app.router.lifespan_context(app):
                self.assertTrue(fake_db.opened)
                self.assertFalse(fake_db.closed)

                live_before = fake_db.connectivity_calls
                st_live, body_live = await _asgi_get(app, "/live")
                self.assertEqual(st_live, 200)
                self.assertEqual(body_live, {"status": "ok", "service": "bhxh-query-api"})
                self.assertEqual(fake_db.connectivity_calls, live_before)

                st_health, body_health = await _asgi_get(app, "/health")
                self.assertEqual(st_health, 200)
                self.assertEqual(
                    body_health,
                    {"status": "ok", "database": "connected", "schema": "ready"},
                )

            self.assertTrue(fake_db.closed)

        asyncio.run(scenario())

    def test_health_returns_503_on_db_failure_while_live_stays_200(self) -> None:
        async def scenario() -> None:
            cfg = Settings.from_env(_valid_env())
            fake_db = FakeDatabase()
            app = create_app(settings=cfg, db=fake_db)

            async with app.router.lifespan_context(app):
                fake_db.fail_connectivity = True
                st_health, body_health = await _asgi_get(app, "/health")
                self.assertEqual(st_health, 503)
                self.assertEqual(
                    body_health,
                    {"status": "unavailable", "database": "unavailable", "schema": "unknown"},
                )

                st_live, body_live = await _asgi_get(app, "/live")
                self.assertEqual(st_live, 200)
                self.assertEqual(body_live, {"status": "ok", "service": "bhxh-query-api"})

        asyncio.run(scenario())

    def test_health_returns_503_when_schema_unavailable(self) -> None:
        async def scenario() -> None:
            cfg = Settings.from_env(_valid_env())
            fake_db = FakeDatabase()
            app = create_app(settings=cfg, db=fake_db)

            async with app.router.lifespan_context(app):
                fake_db.fail_schema = True
                st_health, body_health = await _asgi_get(app, "/health")
                self.assertEqual(st_health, 503)
                self.assertEqual(
                    body_health,
                    {"status": "unavailable", "database": "connected", "schema": "unavailable"},
                )

                fake_db.fail_schema = False
                fake_db.fail_schema_with_conn_drop = True
                st_drop, body_drop = await _asgi_get(app, "/health")
                self.assertEqual(st_drop, 503)
                self.assertEqual(
                    body_drop,
                    {"status": "unavailable", "database": "unavailable", "schema": "unknown"},
                )

        asyncio.run(scenario())

    def test_startup_failure_cleans_up_pool_with_sanitized_exception(self) -> None:
        async def scenario() -> None:
            cfg = Settings.from_env(_valid_env())
            fake_db = FakeDatabase()
            fake_db.fail_connectivity = True
            app = create_app(settings=cfg, db=fake_db)

            with self.assertRaises(RuntimeError) as ctx:
                async with app.router.lifespan_context(app):
                    pass
            self.assertTrue(fake_db.closed)
            self.assertNotIn(cfg.postgres_password, str(ctx.exception))
            self.assertNotIn(cfg.bhxh_api_bearer_token, str(ctx.exception))

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main(verbosity=2)
