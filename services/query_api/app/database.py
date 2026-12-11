"""Synchronous PostgreSQL connection pool, read-only transactions, and error classification."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import logging
from typing import Any

import psycopg
from psycopg import pq
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from app.config_loader import RuntimeSettings

LOGGER = logging.getLogger("query_api.database")
REPEATABLE_READ_RO_SQL = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
CONNECTION_UNAVAILABLE_SQLSTATES = frozenset({"57P01", "57P02", "57P03"})


class PoolNotOpenError(RuntimeError):
    """Raised when a connection is requested while the pool is closed."""


class QueryDatabase:
    """Bounded read-only Psycopg 3 connection pool."""

    def __init__(self, settings: RuntimeSettings) -> None:
        self._settings = settings
        self._pool: ConnectionPool | None = None

    @property
    def is_open(self) -> bool:
        return self._pool is not None and not self._pool.closed

    def open(self) -> None:
        if self.is_open:
            return
        kwargs = self._settings.psycopg_connection_kwargs()
        kwargs["row_factory"] = dict_row
        pool = ConnectionPool(
            conninfo="",
            kwargs=kwargs,
            min_size=self._settings.db_pool_min_size,
            max_size=self._settings.db_pool_max_size,
            timeout=self._settings.db_pool_timeout,
            open=False,
        )
        try:
            startup_wait = max(self._settings.db_pool_timeout, float(self._settings.db_connect_timeout))
            pool.open(wait=True, timeout=startup_wait)
        except Exception:
            try:
                pool.close()
            except Exception:
                pass
            raise
        self._pool = pool
        LOGGER.info(
            "PostgreSQL pool opened (min=%d, max=%d)",
            self._settings.db_pool_min_size,
            self._settings.db_pool_max_size,
        )

    def close(self) -> None:
        pool = self._pool
        self._pool = None
        if pool is not None and not pool.closed:
            pool.close()
            LOGGER.info("PostgreSQL pool closed")

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[Any]]:
        if not self.is_open or self._pool is None:
            raise PoolNotOpenError("Database connection pool is not open")
        with self._pool.connection(timeout=self._settings.db_pool_timeout) as conn:
            yield conn

    @contextmanager
    def read_only_repeatable_read_transaction(self) -> Iterator[psycopg.Connection[Any]]:
        with self.connection() as conn:
            if conn.info.transaction_status != pq.TransactionStatus.IDLE:
                raise RuntimeError("Pooled connection already has an active transaction")
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(REPEATABLE_READ_RO_SQL)
                yield conn

    def check_connection(self) -> None:
        with self.connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok")
            row = cur.fetchone()
            if not row or row.get("ok") != 1:
                raise RuntimeError("Unexpected connectivity check response")


def classify_database_error(exc: Exception) -> str:
    if isinstance(exc, PoolTimeout):
        return "DATABASE_BUSY"
    sqlstate = getattr(exc, "sqlstate", None)
    if isinstance(exc, psycopg.errors.QueryCanceled) or sqlstate == "57014":
        return "QUERY_TIMEOUT"
    if isinstance(exc, (PoolNotOpenError, psycopg.OperationalError, psycopg.InterfaceError, TimeoutError)):
        return "DATABASE_UNAVAILABLE"
    if isinstance(sqlstate, str) and (sqlstate.startswith("08") or sqlstate in CONNECTION_UNAVAILABLE_SQLSTATES):
        return "DATABASE_UNAVAILABLE"
    return "INTERNAL_ERROR"
