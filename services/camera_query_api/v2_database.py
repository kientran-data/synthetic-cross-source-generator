"""Synchronous Psycopg 3 connection pool, transactions, and error classification for Camera API v2."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import logging
from typing import Any

import psycopg
from psycopg import pq
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from v2_config import CameraV2Settings
from v2_queries import SELECT_COLUMNS_SQL

LOGGER = logging.getLogger("camera_query_api.v2.database")

CONNECTIVITY_CHECK_SQL = "SELECT 1 AS ok"
SCHEMA_ACCESS_CHECK_SQL = f"SELECT {SELECT_COLUMNS_SQL} FROM public.camera_observations LIMIT 0"
REPEATABLE_READ_RO_SQL = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"

CONNECTION_UNAVAILABLE_SQLSTATES = frozenset({"57P01", "57P02", "57P03"})


class PoolNotOpenError(RuntimeError):
    """Raised when a connection is requested while the v2 pool is closed or uninitialized."""


class CameraV2Database:
    """Manages an explicit read-only Psycopg 3 synchronous connection pool for Camera API v2."""

    def __init__(self, settings: CameraV2Settings) -> None:
        self._settings = settings
        self._pool: ConnectionPool | None = None

    @property
    def is_open(self) -> bool:
        """Return True when the underlying connection pool is initialized and open."""
        return self._pool is not None and not self._pool.closed

    def open(self) -> None:
        """Initialize and open the PostgreSQL connection pool with bounded wait."""
        if self.is_open:
            return

        kwargs = self._settings.psycopg_connection_kwargs()
        kwargs["row_factory"] = dict_row

        pool = ConnectionPool(
            conninfo="",
            kwargs=kwargs,
            min_size=self._settings.pool_min_size,
            max_size=self._settings.pool_max_size,
            timeout=self._settings.pool_timeout,
            open=False,
        )
        try:
            startup_wait = max(self._settings.pool_timeout, float(self._settings.connect_timeout))
            pool.open(wait=True, timeout=startup_wait)
        except Exception:
            try:
                pool.close()
            except Exception:
                LOGGER.warning("Failed to close partially initialized v2 connection pool")
            raise

        self._pool = pool
        LOGGER.info(
            "Camera v2 PostgreSQL connection pool opened (min_size=%d, max_size=%d)",
            self._settings.pool_min_size,
            self._settings.pool_max_size,
        )

    def close(self) -> None:
        """Safely close the connection pool and release all connections."""
        pool = self._pool
        self._pool = None
        if pool is not None and not pool.closed:
            pool.close()
            LOGGER.info("Camera v2 PostgreSQL connection pool closed")

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[Any]]:
        """Acquire a pooled connection and guarantee safe release."""
        if not self.is_open or self._pool is None:
            raise PoolNotOpenError("Camera v2 database connection pool is not open")

        with self._pool.connection(timeout=self._settings.pool_timeout) as conn:
            yield conn

    @contextmanager
    def read_only_repeatable_read_transaction(self) -> Iterator[psycopg.Connection[Any]]:
        """Execute a single REPEATABLE READ, READ ONLY transaction on one pooled connection."""
        with self.connection() as conn:
            if conn.info.transaction_status != pq.TransactionStatus.IDLE:
                raise RuntimeError("Pooled connection already has an active transaction")
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(REPEATABLE_READ_RO_SQL)
                yield conn

    def check_connection(self) -> None:
        """Verify PostgreSQL connectivity using a lightweight SELECT 1 query."""
        with self.connection() as conn, conn.cursor() as cur:
            cur.execute(CONNECTIVITY_CHECK_SQL)
            row = cur.fetchone()
            if not row or row.get("ok") != 1:
                raise RuntimeError("Unexpected result from database connectivity check")

    def check_schema_accessible(self) -> None:
        """Verify all 21 source columns of public.camera_observations are accessible without returning rows."""
        with self.connection() as conn, conn.cursor() as cur:
            cur.execute(SCHEMA_ACCESS_CHECK_SQL)

    def get_pool_stats(self) -> dict[str, int]:
        """Return runtime pool statistics for diagnostics and verification."""
        if not self.is_open or self._pool is None:
            return {}
        return dict(self._pool.get_stats())


def classify_database_error(exc: Exception) -> str:
    """Classify a database exception into a sanitized v2 API error code."""
    if isinstance(exc, PoolTimeout):
        return "DATABASE_BUSY"

    sqlstate = getattr(exc, "sqlstate", None)
    if isinstance(exc, psycopg.errors.QueryCanceled) or sqlstate == "57014":
        return "QUERY_TIMEOUT"

    if isinstance(
        exc,
        (
            PoolNotOpenError,
            psycopg.OperationalError,
            psycopg.InterfaceError,
            TimeoutError,
        ),
    ):
        return "DATABASE_UNAVAILABLE"

    if isinstance(sqlstate, str) and (
        sqlstate.startswith("08") or sqlstate in CONNECTION_UNAVAILABLE_SQLSTATES
    ):
        return "DATABASE_UNAVAILABLE"

    return "INTERNAL_ERROR"


def is_connection_error(exc: Exception) -> bool:
    """Return True if an exception represents DB connectivity failure or pool exhaustion."""
    return classify_database_error(exc) in {"DATABASE_BUSY", "DATABASE_UNAVAILABLE"}
