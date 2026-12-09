"""One-shot PostgreSQL schema, index, and least-privilege role initializer.

Initializes and validates:
  - public.social_insurance (BHXH source table + approved indexes + bhxh_query_ro)
  - public.camera_observations (Camera source table + approved indexes + camera_query_ro)

Non-destructive by design:
  - Never executes DROP, TRUNCATE, DELETE, ALTER TABLE, or CSV COPY/INSERT.
  - Never rotates passwords of existing database roles automatically.
  - Fails closed (nonzero exit) on schema mismatch, invalid index definition,
    or over-privileged existing reader roles.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import logging
import math
import os
from pathlib import Path
import re
import sys
import time
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

LOGGER = logging.getLogger("schema_initializer")

VALID_LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"})
IDENTIFIER_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
MIN_READER_PASSWORD_LENGTH = 12

# Deterministic 64-bit advisory lock key exclusive to schema-initializer.
ADVISORY_LOCK_KEY = 7_070_701_001

# Explicit allowlist of trusted SQL artifacts (relative to sql_dir).
TABLE_DDL_ARTIFACTS: tuple[str, ...] = (
    "init/001_social_insurance.sql",
    "init/002_camera_observations.sql",
)

INDEX_MIGRATION_ARTIFACTS: tuple[str, ...] = (
    "migrations/002_camera_query_indexes.sql",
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


@dataclass(frozen=True)
class ColumnSpec:
    """Expected PostgreSQL column metadata."""

    name: str
    pg_type: str
    require_not_null: bool


@dataclass(frozen=True)
class IndexSpec:
    """Expected PostgreSQL B-tree index metadata."""

    name: str
    columns: tuple[tuple[str, bool], ...]  # (column_name, is_desc)
    is_unique: bool = False
    is_primary: bool = False


@dataclass(frozen=True)
class TableSpec:
    """Expected PostgreSQL source table schema specification."""

    schema: str
    table: str
    columns: tuple[ColumnSpec, ...]
    primary_key: tuple[str, ...]
    indexes: tuple[IndexSpec, ...]


SOCIAL_INSURANCE_SPEC = TableSpec(
    schema="public",
    table="social_insurance",
    columns=(
        ColumnSpec("insurance_start_date", "date", True),
        ColumnSpec("medical_facility_code", "text", True),
        ColumnSpec("initial_care_facility", "text", True),
        ColumnSpec("insurance_agency_name", "text", True),
        ColumnSpec("full_name", "text", True),
        ColumnSpec("date_of_birth", "date", True),
        ColumnSpec("gender", "text", True),
        ColumnSpec("insurance_number", "text", True),
        ColumnSpec("health_insurance_number", "text", True),
        ColumnSpec("ethnicity", "text", True),
        ColumnSpec("residence_commune", "text", True),
        ColumnSpec("residence_province", "text", True),
        ColumnSpec("residence_commune_old", "text", True),
        ColumnSpec("residence_district_old", "text", True),
        ColumnSpec("residence_province_old", "text", True),
        ColumnSpec("residence_commune_new", "text", True),
        ColumnSpec("residence_province_new", "text", True),
        ColumnSpec("residence_address_old", "text", True),
        ColumnSpec("residence_address_new", "text", True),
        ColumnSpec("identity_document_number", "text", True),
        ColumnSpec("identity_document_type", "text", True),
        ColumnSpec("nationality", "text", True),
        ColumnSpec("insurance_salary", "numeric(12,2)", True),
        ColumnSpec("occupation", "text", True),
        ColumnSpec("employer_name", "text", True),
        ColumnSpec("employer_tax_token", "text", True),
    ),
    primary_key=("insurance_number", "insurance_start_date", "employer_tax_token"),
    indexes=(
        IndexSpec(
            name="social_insurance_pkey",
            columns=(
                ("insurance_number", False),
                ("insurance_start_date", False),
                ("employer_tax_token", False),
            ),
            is_unique=True,
            is_primary=True,
        ),
        IndexSpec(
            name="idx_social_insurance_start_date",
            columns=(
                ("insurance_start_date", True),
                ("insurance_number", False),
                ("employer_tax_token", False),
            ),
        ),
        IndexSpec(
            name="idx_social_insurance_province_date",
            columns=(
                ("residence_province", False),
                ("insurance_start_date", True),
                ("insurance_number", False),
                ("employer_tax_token", False),
            ),
        ),
    ),
)

CAMERA_OBSERVATIONS_SPEC = TableSpec(
    schema="public",
    table="camera_observations",
    columns=(
        ColumnSpec("observation_id", "text", True),
        ColumnSpec("camera_id", "text", False),
        ColumnSpec("location_code", "text", False),
        ColumnSpec("camera_name", "text", False),
        ColumnSpec("road_name", "text", False),
        ColumnSpec("province_name", "text", False),
        ColumnSpec("latitude", "double precision", False),
        ColumnSpec("longitude", "double precision", False),
        ColumnSpec("observed_at", "timestamp with time zone", False),
        ColumnSpec("detected_plate_number", "text", False),
        ColumnSpec("detected_plate_color", "text", False),
        ColumnSpec("detected_vehicle_type", "text", False),
        ColumnSpec("confidence_score", "double precision", False),
        ColumnSpec("speed_kph", "double precision", False),
        ColumnSpec("lane_number", "integer", False),
        ColumnSpec("image_snapshot_path", "text", False),
        ColumnSpec("observation_direction", "text", False),
        ColumnSpec("camera_location_address", "text", False),
        ColumnSpec("camera_managing_agency", "text", False),
        ColumnSpec("source_updated_at", "timestamp with time zone", False),
        ColumnSpec("plate_crop_image_path", "text", False),
    ),
    primary_key=("observation_id",),
    indexes=(
        IndexSpec(
            name="camera_observations_pkey",
            columns=(("observation_id", False),),
            is_unique=True,
            is_primary=True,
        ),
        IndexSpec(
            name="idx_camera_observations_camera_observed",
            columns=(
                ("camera_id", False),
                ("observed_at", True),
                ("observation_id", False),
            ),
        ),
        IndexSpec(
            name="idx_camera_observations_source_updated",
            columns=(
                ("source_updated_at", False),
                ("observation_id", False),
            ),
        ),
        IndexSpec(
            name="idx_camera_observations_road_observed",
            columns=(
                ("road_name", False),
                ("observed_at", True),
                ("observation_id", False),
            ),
        ),
        IndexSpec(
            name="idx_camera_observations_observed",
            columns=(
                ("observed_at", True),
                ("observation_id", False),
            ),
        ),
    ),
)

ALL_TABLE_SPECS: tuple[TableSpec, ...] = (
    SOCIAL_INSURANCE_SPEC,
    CAMERA_OBSERVATIONS_SPEC,
)


class SchemaInitializationError(RuntimeError):
    """Sanitized failure raised when schema, index, or role validation fails."""


def _read_required_str(environ: Mapping[str, str], name: str, *, strip: bool = True) -> str:
    raw = environ.get(name)
    if raw is None:
        raise ValueError(f"Missing required environment variable: {name}")
    val = raw.strip() if strip else raw
    if not val or not val.strip():
        raise ValueError(f"Environment variable must not be empty: {name}")
    return val


def _read_password(environ: Mapping[str, str], name: str, *, min_len: int = 1) -> str:
    raw = environ.get(name)
    if raw is None or not raw or not raw.strip():
        raise ValueError(f"Missing required environment variable: {name}")
    if len(raw) < min_len:
        raise ValueError(f"{name} must be at least {min_len} characters long")
    return raw


def _read_identifier(environ: Mapping[str, str], name: str, default: str) -> str:
    raw = environ.get(name)
    value = default if raw is None or not raw.strip() else raw.strip()
    if not IDENTIFIER_RE.fullmatch(value):
        raise ValueError(f"Invalid PostgreSQL identifier for {name}")
    return value


def _read_int(
    environ: Mapping[str, str],
    name: str,
    default: int,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    raw = environ.get(name)
    if raw is None or not raw.strip():
        value = default
    else:
        try:
            value = int(raw.strip())
        except ValueError as exc:
            raise ValueError(f"Invalid integer for {name}") from exc
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}")
    return value


def _read_positive_float(environ: Mapping[str, str], name: str, default: float) -> float:
    raw = environ.get(name)
    if raw is None or not raw.strip():
        value = float(default)
    else:
        try:
            value = float(raw.strip())
        except ValueError as exc:
            raise ValueError(f"Invalid number for {name}") from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return value


def _read_log_level(environ: Mapping[str, str], name: str = "LOG_LEVEL", default: str = "INFO") -> str:
    raw = environ.get(name)
    level = default if raw is None or not raw.strip() else raw.strip().upper()
    if level not in VALID_LOG_LEVELS:
        allowed = ", ".join(sorted(VALID_LOG_LEVELS))
        raise ValueError(f"Invalid {name}: expected one of {allowed}")
    return level


def _default_sql_dir() -> Path:
    container_dir = Path("/app/sql")
    if container_dir.is_dir():
        return container_dir
    return Path(__file__).resolve().parents[2] / "database"


@dataclass(frozen=True)
class InitializerSettings:
    """Validated runtime configuration for schema-initializer."""

    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str = field(repr=False)
    bhxh_reader_user: str
    bhxh_reader_password: str = field(repr=False)
    camera_reader_user: str
    camera_reader_password: str = field(repr=False)
    sql_dir: Path
    max_retries: int = 20
    retry_delay_seconds: float = 2.0
    connect_timeout: int = 5
    lock_timeout_ms: int = 30000
    statement_timeout_ms: int = 300000
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        if self.bhxh_reader_user == self.camera_reader_user:
            raise ValueError("BHXH_DB_READER_USER and CAMERA_DB_READER_USER must be distinct roles")
        for role_name in (self.bhxh_reader_user, self.camera_reader_user):
            if role_name in {"postgres", self.db_user}:
                raise ValueError(f"Reader role {role_name!r} must not reuse administrative account")

    def __repr__(self) -> str:
        return (
            "InitializerSettings("
            f"db_host={self.db_host!r}, db_port={self.db_port!r}, "
            f"db_name={self.db_name!r}, db_user={self.db_user!r}, "
            "db_password='***', "
            f"bhxh_reader_user={self.bhxh_reader_user!r}, bhxh_reader_password='***', "
            f"camera_reader_user={self.camera_reader_user!r}, camera_reader_password='***', "
            f"sql_dir={str(self.sql_dir)!r}, max_retries={self.max_retries!r}, "
            f"retry_delay_seconds={self.retry_delay_seconds!r}, "
            f"connect_timeout={self.connect_timeout!r}, "
            f"lock_timeout_ms={self.lock_timeout_ms!r}, "
            f"statement_timeout_ms={self.statement_timeout_ms!r}, "
            f"log_level={self.log_level!r})"
        )

    def safe_summary(self) -> dict[str, Any]:
        return {
            "db_host": self.db_host,
            "db_port": self.db_port,
            "db_name": self.db_name,
            "db_user": self.db_user,
            "bhxh_reader_user": self.bhxh_reader_user,
            "camera_reader_user": self.camera_reader_user,
            "max_retries": self.max_retries,
            "retry_delay_seconds": self.retry_delay_seconds,
            "connect_timeout": self.connect_timeout,
            "lock_timeout_ms": self.lock_timeout_ms,
            "statement_timeout_ms": self.statement_timeout_ms,
            "log_level": self.log_level,
        }

    def psycopg_connect_kwargs(self) -> dict[str, Any]:
        options = (
            f"-c lock_timeout={self.lock_timeout_ms} "
            f"-c statement_timeout={self.statement_timeout_ms}"
        )
        return {
            "host": self.db_host,
            "port": self.db_port,
            "dbname": self.db_name,
            "user": self.db_user,
            "password": self.db_password,
            "connect_timeout": self.connect_timeout,
            "autocommit": True,
            "row_factory": dict_row,
            "options": options,
        }

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> InitializerSettings:
        env = os.environ if environ is None else environ
        raw_sql_dir = env.get("SCHEMA_INIT_SQL_DIR")
        sql_dir = Path(raw_sql_dir.strip()) if raw_sql_dir and raw_sql_dir.strip() else _default_sql_dir()
        return cls(
            db_host=_read_required_str(env, "SCHEMA_INIT_DB_HOST"),
            db_port=_read_int(env, "SCHEMA_INIT_DB_PORT", 5432, min_value=1, max_value=65535),
            db_name=_read_required_str(env, "SCHEMA_INIT_DB_NAME"),
            db_user=_read_required_str(env, "SCHEMA_INIT_DB_USER"),
            db_password=_read_password(env, "SCHEMA_INIT_DB_PASSWORD", min_len=1),
            bhxh_reader_user=_read_identifier(env, "BHXH_DB_READER_USER", "bhxh_query_ro"),
            bhxh_reader_password=_read_password(
                env, "BHXH_DB_READER_PASSWORD", min_len=MIN_READER_PASSWORD_LENGTH
            ),
            camera_reader_user=_read_identifier(env, "CAMERA_DB_READER_USER", "camera_query_ro"),
            camera_reader_password=_read_password(
                env, "CAMERA_DB_READER_PASSWORD", min_len=MIN_READER_PASSWORD_LENGTH
            ),
            sql_dir=sql_dir,
            max_retries=_read_int(env, "SCHEMA_INIT_MAX_RETRIES", 20, min_value=1, max_value=120),
            retry_delay_seconds=_read_positive_float(env, "SCHEMA_INIT_RETRY_DELAY_SECONDS", 2.0),
            connect_timeout=_read_int(env, "SCHEMA_INIT_CONNECT_TIMEOUT", 5, min_value=1, max_value=60),
            lock_timeout_ms=_read_int(env, "SCHEMA_INIT_LOCK_TIMEOUT_MS", 30000, min_value=1000),
            statement_timeout_ms=_read_int(env, "SCHEMA_INIT_STATEMENT_TIMEOUT_MS", 300000, min_value=1000),
            log_level=_read_log_level(env, "LOG_LEVEL", "INFO"),
        )


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    LOGGER.setLevel(level)


def _resolve_sql_artifact(sql_dir: Path, relative_path: str) -> Path:
    root = sql_dir.resolve()
    target = (root / relative_path).resolve()
    if root not in target.parents or not target.is_file():
        raise SchemaInitializationError(f"Approved SQL artifact not found: {relative_path}")
    return target


def connect_with_retry(settings: InitializerSettings) -> psycopg.Connection[Any]:
    """Wait for PostgreSQL readiness with bounded retries."""
    kwargs = settings.psycopg_connect_kwargs()
    last_error_type = "UnknownError"
    for attempt in range(1, settings.max_retries + 1):
        try:
            conn = psycopg.connect(**kwargs)
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                row = cur.fetchone()
                if not row or row.get("ok") != 1:
                    conn.close()
                    raise RuntimeError("Unexpected SELECT 1 response")
            LOGGER.info("Connected to PostgreSQL on attempt %d/%d", attempt, settings.max_retries)
            return conn
        except Exception as exc:
            last_error_type = type(exc).__name__
            LOGGER.warning(
                "PostgreSQL not ready (attempt %d/%d, error_type=%s)",
                attempt,
                settings.max_retries,
                last_error_type,
            )
            if attempt < settings.max_retries:
                time.sleep(settings.retry_delay_seconds)

    raise SchemaInitializationError(
        f"PostgreSQL remained unavailable after {settings.max_retries} attempts ({last_error_type})"
    )


def execute_sql_artifact(conn: psycopg.Connection[Any], sql_dir: Path, relative_path: str) -> None:
    """Execute a single approved SQL script safely in autocommit mode so its BEGIN/COMMIT is atomic."""
    artifact = _resolve_sql_artifact(sql_dir, relative_path)
    script = artifact.read_text(encoding="utf-8-sig")
    if not script.strip():
        raise SchemaInitializationError(f"SQL artifact is empty: {relative_path}")
    LOGGER.info("Applying approved SQL artifact: %s", relative_path)
    with conn.cursor() as cur:
        cur.execute(script)


def validate_table_schema(conn: psycopg.Connection[Any], spec: TableSpec) -> None:
    """Validate table existence, columns, types, nullability, PK, and absence of GT columns."""
    errors: list[str] = []
    qualified = f"{spec.schema}.{spec.table}"

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_type
            FROM information_schema.tables
            WHERE table_schema = %s AND table_name = %s
            """,
            (spec.schema, spec.table),
        )
        tbl = cur.fetchone()
        if not tbl or tbl["table_type"] != "BASE TABLE":
            raise SchemaInitializationError(f"Required base table missing: {qualified}")

        cur.execute(
            """
            SELECT
                a.attname AS column_name,
                pg_catalog.format_type(a.atttypid, a.atttypmod) AS pg_type,
                a.attnotnull AS not_null
            FROM pg_catalog.pg_attribute a
            JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = %s
              AND c.relname = %s
              AND a.attnum > 0
              AND NOT a.attisdropped
            ORDER BY a.attnum ASC
            """,
            (spec.schema, spec.table),
        )
        actual_cols = cur.fetchall()

        cur.execute(
            """
            SELECT a.attname AS column_name
            FROM pg_catalog.pg_constraint con
            JOIN pg_catalog.pg_class c ON c.oid = con.conrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            JOIN LATERAL unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord) ON TRUE
            JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum
            WHERE n.nspname = %s
              AND c.relname = %s
              AND con.contype = 'p'
            ORDER BY k.ord ASC
            """,
            (spec.schema, spec.table),
        )
        actual_pk = tuple(row["column_name"] for row in cur.fetchall())

    actual_by_name = {row["column_name"]: row for row in actual_cols}
    expected_names = {col.name for col in spec.columns}
    actual_names = set(actual_by_name.keys())

    forbidden_found = sorted(actual_names & FORBIDDEN_GROUND_TRUTH_COLUMNS)
    if forbidden_found:
        errors.append(f"forbidden Ground Truth columns present: {forbidden_found}")

    missing_cols = [col.name for col in spec.columns if col.name not in actual_by_name]
    if missing_cols:
        errors.append(f"missing columns: {missing_cols}")

    extra_cols = sorted(actual_names - expected_names - FORBIDDEN_GROUND_TRUTH_COLUMNS)
    if extra_cols:
        errors.append(f"unexpected columns: {extra_cols}")

    for col in spec.columns:
        actual = actual_by_name.get(col.name)
        if actual is None:
            continue
        if actual["pg_type"] != col.pg_type:
            errors.append(
                f"column {col.name} type mismatch (expected {col.pg_type}, got {actual['pg_type']})"
            )
        if col.require_not_null and not actual["not_null"]:
            errors.append(f"column {col.name} must be NOT NULL")

    if actual_pk != spec.primary_key:
        errors.append(f"primary key mismatch (expected {list(spec.primary_key)}, got {list(actual_pk)})")

    if errors:
        raise SchemaInitializationError(
            f"Incompatible schema on {qualified}: " + "; ".join(errors)
        )

    LOGGER.info(
        "Validated table schema %s (%d columns, PK=%s)",
        qualified,
        len(actual_cols),
        list(actual_pk),
    )


def validate_table_indexes(conn: psycopg.Connection[Any], spec: TableSpec) -> None:
    """Validate required index names, B-tree access method, validity, uniqueness, and exact key order."""
    qualified = f"{spec.schema}.{spec.table}"

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                ic.relname AS index_name,
                am.amname AS access_method,
                ix.indisunique AS is_unique,
                ix.indisprimary AS is_primary,
                ix.indisvalid AS is_valid,
                ix.indisready AS is_ready,
                (ix.indpred IS NOT NULL) AS is_partial,
                array_agg(a.attname ORDER BY k.ord) AS key_columns,
                array_agg(((ix.indoption[k.ord - 1] & 1) <> 0) ORDER BY k.ord) AS key_desc_flags
            FROM pg_catalog.pg_index ix
            JOIN pg_catalog.pg_class tc ON tc.oid = ix.indrelid
            JOIN pg_catalog.pg_namespace tn ON tn.oid = tc.relnamespace
            JOIN pg_catalog.pg_class ic ON ic.oid = ix.indexrelid
            JOIN pg_catalog.pg_am am ON am.oid = ic.relam
            JOIN LATERAL unnest(ix.indkey::int2[]) WITH ORDINALITY AS k(attnum, ord)
              ON k.ord <= ix.indnkeyatts
            LEFT JOIN pg_catalog.pg_attribute a
              ON a.attrelid = tc.oid AND a.attnum = k.attnum
            WHERE tn.nspname = %s
              AND tc.relname = %s
            GROUP BY ic.relname, am.amname, ix.indisunique, ix.indisprimary,
                     ix.indisvalid, ix.indisready, ix.indpred
            """,
            (spec.schema, spec.table),
        )
        actual_indexes = {row["index_name"]: row for row in cur.fetchall()}

    errors: list[str] = []
    for expected in spec.indexes:
        actual = actual_indexes.get(expected.name)
        if actual is None:
            errors.append(f"missing index {expected.name}")
            continue
        if not actual["is_valid"] or not actual["is_ready"]:
            errors.append(f"index {expected.name} is not valid/ready")
            continue
        if actual["access_method"] != "btree":
            errors.append(f"index {expected.name} expected btree, got {actual['access_method']}")
        if actual["is_partial"]:
            errors.append(f"index {expected.name} must not be a partial index")
        if expected.is_primary and not actual["is_primary"]:
            errors.append(f"index {expected.name} must be the primary key index")
        if expected.is_unique and not actual["is_unique"]:
            errors.append(f"index {expected.name} must be unique")

        actual_key_spec = tuple(
            zip(actual["key_columns"] or [], actual["key_desc_flags"] or [], strict=True)
        )
        if actual_key_spec != expected.columns:
            errors.append(
                f"index {expected.name} definition mismatch "
                f"(expected {list(expected.columns)}, got {list(actual_key_spec)})"
            )

    if errors:
        raise SchemaInitializationError(
            f"Index validation failed on {qualified}: " + "; ".join(errors)
        )

    LOGGER.info("Validated %d required indexes on %s", len(spec.indexes), qualified)


def ensure_and_audit_reader_role(
    conn: psycopg.Connection[Any],
    *,
    role_name: str,
    password: str,
    allowed_table: TableSpec,
    other_tables: tuple[TableSpec, ...],
) -> None:
    """Create missing read-only role without rotating existing passwords, grant SELECT, and audit effective privileges."""
    role_ident = sql.Identifier(role_name)
    table_ident = sql.Identifier(allowed_table.schema, allowed_table.table)
    schema_ident = sql.Identifier(allowed_table.schema)

    with conn.cursor() as cur:
        cur.execute("SELECT current_database() AS db_name")
        db_name = cur.fetchone()["db_name"]
        db_ident = sql.Identifier(db_name)

        cur.execute(
            """
            SELECT rolname, rolsuper, rolcreatedb, rolcreaterole,
                   rolinherit, rolcanlogin, rolreplication, rolbypassrls
            FROM pg_catalog.pg_roles
            WHERE rolname = %s
            """,
            (role_name,),
        )
        existing_role = cur.fetchone()

    if existing_role is None:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL(
                        "CREATE ROLE {} WITH LOGIN PASSWORD {} "
                        "NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS"
                    ).format(role_ident, sql.Literal(password))
                )
        LOGGER.info("Created read-only role %s", role_name)
    else:
        LOGGER.info("Role %s already exists; preserving existing password without rotation", role_name)

    # Apply idempotent minimum grants required for read-only API operation.
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db_ident, role_ident))
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema_ident, role_ident))
            cur.execute(sql.SQL("GRANT SELECT ON TABLE {} TO {}").format(table_ident, role_ident))

    # Audit role attributes, memberships, ownership, and EFFECTIVE privileges (incl. PUBLIC & inheritance).
    violations: list[str] = []
    allowed_qualified = f"{allowed_table.schema}.{allowed_table.table}"

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT rolsuper, rolcreatedb, rolcreaterole, rolcanlogin, rolreplication, rolbypassrls
            FROM pg_catalog.pg_roles
            WHERE rolname = %s
            """,
            (role_name,),
        )
        attrs = cur.fetchone()
        if attrs is None:
            raise SchemaInitializationError(f"Role {role_name} disappeared during audit")
        if not attrs["rolcanlogin"]:
            violations.append("role lacks LOGIN privilege")
        for flag in ("rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication", "rolbypassrls"):
            if attrs[flag]:
                violations.append(f"role has prohibited attribute {flag}=true")

        cur.execute(
            """
            SELECT r_parent.rolname AS parent_role
            FROM pg_catalog.pg_auth_members m
            JOIN pg_catalog.pg_roles r_member ON r_member.oid = m.member
            JOIN pg_catalog.pg_roles r_parent ON r_parent.oid = m.roleid
            WHERE r_member.rolname = %s
            ORDER BY r_parent.rolname
            """,
            (role_name,),
        )
        parent_roles = [row["parent_role"] for row in cur.fetchall()]
        if parent_roles:
            violations.append(f"role belongs to unexpected parent roles: {parent_roles}")

        cur.execute(
            """
            SELECT schemaname || '.' || tablename AS full_table
            FROM pg_catalog.pg_tables
            WHERE tableowner = %s
              AND schemaname = %s
              AND tablename = ANY(%s)
            """,
            (
                role_name,
                allowed_table.schema,
                [allowed_table.table, *(t.table for t in other_tables)],
            ),
        )
        owned_tables = [row["full_table"] for row in cur.fetchall()]
        if owned_tables:
            violations.append(f"role owns source tables: {owned_tables}")

        cur.execute(
            """
            SELECT
                has_database_privilege(%s, current_database(), 'CONNECT') AS db_connect,
                has_database_privilege(%s, current_database(), 'CREATE') AS db_create,
                has_schema_privilege(%s, %s, 'USAGE') AS schema_usage,
                has_schema_privilege(%s, %s, 'CREATE') AS schema_create,
                has_table_privilege(%s, %s, 'SELECT') AS tbl_select,
                has_table_privilege(%s, %s, 'INSERT') AS tbl_insert,
                has_table_privilege(%s, %s, 'UPDATE') AS tbl_update,
                has_table_privilege(%s, %s, 'DELETE') AS tbl_delete,
                has_table_privilege(%s, %s, 'TRUNCATE') AS tbl_truncate,
                has_table_privilege(%s, %s, 'REFERENCES') AS tbl_references,
                has_table_privilege(%s, %s, 'TRIGGER') AS tbl_trigger
            """,
            (
                role_name,
                role_name,
                role_name,
                allowed_table.schema,
                role_name,
                allowed_table.schema,
                role_name,
                allowed_qualified,
                role_name,
                allowed_qualified,
                role_name,
                allowed_qualified,
                role_name,
                allowed_qualified,
                role_name,
                allowed_qualified,
                role_name,
                allowed_qualified,
                role_name,
                allowed_qualified,
            ),
        )
        privs = cur.fetchone()
        if not privs["db_connect"]:
            violations.append("missing CONNECT on target database")
        if privs["db_create"]:
            violations.append("unexpected CREATE privilege on target database")
        if not privs["schema_usage"]:
            violations.append(f"missing USAGE on schema {allowed_table.schema}")
        if privs["schema_create"]:
            violations.append(f"unexpected CREATE privilege on schema {allowed_table.schema}")
        if not privs["tbl_select"]:
            violations.append(f"missing SELECT on {allowed_qualified}")
        for write_key in ("tbl_insert", "tbl_update", "tbl_delete", "tbl_truncate", "tbl_references", "tbl_trigger"):
            if privs[write_key]:
                violations.append(f"unexpected {write_key.removeprefix('tbl_').upper()} on {allowed_qualified}")

        for other in other_tables:
            other_qualified = f"{other.schema}.{other.table}"
            for perm in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                cur.execute("SELECT has_table_privilege(%s, %s, %s) AS granted", (role_name, other_qualified, perm))
                if cur.fetchone()["granted"]:
                    violations.append(f"unexpected cross-table {perm} on {other_qualified}")

    if violations:
        raise SchemaInitializationError(
            f"Privilege audit failed for role {role_name}: " + "; ".join(violations)
        )

    LOGGER.info("Audited least-privilege read-only role %s -> SELECT on %s", role_name, allowed_qualified)


def run_initialization(settings: InitializerSettings) -> None:
    """Execute full idempotent schema, index, and role initialization under an advisory lock."""
    LOGGER.info("Starting schema initialization with config=%s", settings.safe_summary())
    conn = connect_with_retry(settings)
    lock_acquired = False
    try:
        with conn.cursor() as cur:
            LOGGER.info("Acquiring PostgreSQL advisory lock key=%d", ADVISORY_LOCK_KEY)
            cur.execute("SELECT pg_advisory_lock(%s)", (ADVISORY_LOCK_KEY,))
            lock_acquired = True

        # 1. Apply approved table DDL artifacts (non-destructive IF NOT EXISTS)
        for artifact in TABLE_DDL_ARTIFACTS:
            execute_sql_artifact(conn, settings.sql_dir, artifact)

        # 2. Validate existing/created table schemas before creating additional indexes
        for spec in ALL_TABLE_SPECS:
            validate_table_schema(conn, spec)

        # 3. Apply approved index migration artifacts (non-destructive IF NOT EXISTS)
        for artifact in INDEX_MIGRATION_ARTIFACTS:
            execute_sql_artifact(conn, settings.sql_dir, artifact)

        # 4. Validate all required primary keys and secondary index definitions
        for spec in ALL_TABLE_SPECS:
            validate_table_indexes(conn, spec)

        # 5. Create (if missing), grant, and audit least-privilege API reader roles
        ensure_and_audit_reader_role(
            conn,
            role_name=settings.bhxh_reader_user,
            password=settings.bhxh_reader_password,
            allowed_table=SOCIAL_INSURANCE_SPEC,
            other_tables=(CAMERA_OBSERVATIONS_SPEC,),
        )
        ensure_and_audit_reader_role(
            conn,
            role_name=settings.camera_reader_user,
            password=settings.camera_reader_password,
            allowed_table=CAMERA_OBSERVATIONS_SPEC,
            other_tables=(SOCIAL_INSURANCE_SPEC,),
        )

        LOGGER.info("Schema initialization completed successfully")
    finally:
        if lock_acquired:
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT pg_advisory_unlock(%s)", (ADVISORY_LOCK_KEY,))
                LOGGER.info("Released PostgreSQL advisory lock key=%d", ADVISORY_LOCK_KEY)
            except Exception as unlock_exc:
                LOGGER.warning("Failed to release advisory lock cleanly (%s)", type(unlock_exc).__name__)
        try:
            conn.close()
        except Exception as close_exc:
            LOGGER.warning("Failed to close PostgreSQL connection cleanly (%s)", type(close_exc).__name__)


def main() -> int:
    try:
        settings = InitializerSettings.from_env()
    except ValueError as exc:
        logging.basicConfig(level=logging.ERROR, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
        LOGGER.error("Configuration validation failed: %s", exc)
        return 2

    _configure_logging(settings.log_level)
    try:
        run_initialization(settings)
        return 0
    except SchemaInitializationError as exc:
        LOGGER.error("Schema initialization aborted: %s", exc)
        return 1
    except Exception as exc:
        LOGGER.error("Unexpected schema initialization error (%s)", type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
