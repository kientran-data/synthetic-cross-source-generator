"""Versioned config.json contract and runtime environment settings for Generic Query API."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
from typing import Any

IDENTIFIER_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
ENDPOINT_RE = re.compile(r"^/[A-Za-z0-9/_\-]+$")
BEARER_TOKEN_RE = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")
VALID_LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"})
VALID_PARAM_TYPES = frozenset({"string", "integer", "decimal", "boolean", "date", "timestamp"})
VALID_OPERATORS = frozenset({"eq", "gte", "lte", "gt", "lt", "in"})
VALID_DIRECTIONS = frozenset({"asc", "desc"})
VALID_SERVICE_MODES = frozenset({"query", "batch"})
RESERVED_QUERY_PARAMS = frozenset({"page", "page_size", "cursor"})
MIN_TOKEN_LENGTH = 16


def _require_identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER_RE.fullmatch(value):
        raise ValueError(f"Invalid SQL identifier for {label}")
    return value


def _require_endpoint(value: Any, label: str) -> str:
    if not isinstance(value, str) or not ENDPOINT_RE.fullmatch(value) or "//" in value:
        raise ValueError(f"Invalid endpoint path for {label}")
    return value.rstrip("/") or "/"


def is_valid_bearer_token_syntax(value: str) -> bool:
    return bool(value) and value.isascii() and BEARER_TOKEN_RE.fullmatch(value) is not None


@dataclass(frozen=True)
class InputParamConfig:
    name: str
    column: str
    param_type: str
    operator: str
    required: bool = False
    default: Any = None
    max_length: int = 256
    min_value: float | None = None
    max_value: float | None = None
    max_in_items: int = 100
    accept_date_only: bool = False
    date_only_timezone: str = "UTC"
    date_only_upper_exclusive: bool = False
    range_start_param: str | None = None


@dataclass(frozen=True)
class OutputFieldConfig:
    column: str
    alias: str


@dataclass(frozen=True)
class OrderByConfig:
    column: str
    direction: str


@dataclass(frozen=True)
class PaginationConfig:
    enabled: bool = True
    default_page_size: int = 50
    max_page_size: int = 100
    supports_cursor: bool = True


@dataclass(frozen=True)
class ValidationConfig:
    require_at_least_one_filter: bool = True
    reject_unknown_parameters: bool = True
    reject_duplicate_parameters: bool = True


@dataclass(frozen=True)
class SourceConfig:
    """Validated versioned config.json describing a single PostgreSQL data source."""

    config_version: int
    source_name: str
    endpoint: str
    alias_endpoints: tuple[str, ...]
    db_schema: str
    db_table: str
    input_parameters: tuple[InputParamConfig, ...]
    output_fields: tuple[OutputFieldConfig, ...]
    pagination: PaginationConfig
    validation: ValidationConfig
    order_by: tuple[OrderByConfig, ...]

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SourceConfig:
        if not isinstance(raw, dict):
            raise ValueError("config.json root must be a JSON object")
        version = raw.get("config_version")
        if version != 1:
            raise ValueError(f"Unsupported config_version: {version!r} (expected 1)")

        source_name = _require_identifier(raw.get("source_name"), "source_name")
        endpoint = _require_endpoint(raw.get("endpoint"), "endpoint")

        raw_aliases = raw.get("alias_endpoints") or []
        if not isinstance(raw_aliases, list):
            raise ValueError("alias_endpoints must be a list")
        aliases: list[str] = []
        for idx, item in enumerate(raw_aliases):
            ep = _require_endpoint(item, f"alias_endpoints[{idx}]")
            if ep != endpoint and ep not in aliases:
                aliases.append(ep)

        db_section = raw.get("database")
        if not isinstance(db_section, dict):
            raise ValueError("database section is required")
        db_schema = _require_identifier(db_section.get("schema", "public"), "database.schema")
        db_table = _require_identifier(db_section.get("table"), "database.table")

        raw_inputs = raw.get("input_parameters")
        if not isinstance(raw_inputs, list) or not raw_inputs:
            raise ValueError("input_parameters must be a non-empty list")
        inputs: list[InputParamConfig] = []
        seen_param_names: set[str] = set()
        for idx, item in enumerate(raw_inputs):
            if not isinstance(item, dict):
                raise ValueError(f"input_parameters[{idx}] must be an object")
            pname = _require_identifier(item.get("name"), f"input_parameters[{idx}].name")
            if pname in RESERVED_QUERY_PARAMS:
                raise ValueError(f"Parameter name {pname!r} is reserved for pagination")
            if pname in seen_param_names:
                raise ValueError(f"Duplicate input parameter name: {pname}")
            seen_param_names.add(pname)
            col = _require_identifier(item.get("column"), f"input_parameters[{idx}].column")
            ptype = item.get("type")
            if ptype not in VALID_PARAM_TYPES:
                raise ValueError(f"Unsupported parameter type {ptype!r} for {pname}")
            op = item.get("operator", "eq")
            if op not in VALID_OPERATORS:
                raise ValueError(f"Unsupported operator {op!r} for {pname}")
            if op == "in" and ptype not in {"string", "integer"}:
                raise ValueError(f"Operator 'in' is only supported for string/integer ({pname})")
            max_len = int(item.get("max_length", 256))
            if max_len < 1 or max_len > 4096:
                raise ValueError(f"max_length out of bounds for {pname}")
            max_in = int(item.get("max_in_items", 100))
            if max_in < 1 or max_in > 500:
                raise ValueError(f"max_in_items out of bounds for {pname}")
            range_start = item.get("range_start_param")
            if range_start is not None:
                range_start = _require_identifier(range_start, f"input_parameters[{idx}].range_start_param")
            inputs.append(
                InputParamConfig(
                    name=pname,
                    column=col,
                    param_type=ptype,
                    operator=op,
                    required=bool(item.get("required", False)),
                    default=item.get("default"),
                    max_length=max_len,
                    min_value=item.get("min_value"),
                    max_value=item.get("max_value"),
                    max_in_items=max_in,
                    accept_date_only=bool(item.get("accept_date_only", False)),
                    date_only_timezone=str(item.get("date_only_timezone", "UTC")),
                    date_only_upper_exclusive=bool(item.get("date_only_upper_exclusive", False)),
                    range_start_param=range_start,
                )
            )
        for inp in inputs:
            if inp.range_start_param and inp.range_start_param not in seen_param_names:
                raise ValueError(f"Unknown range_start_param {inp.range_start_param!r} on {inp.name}")

        raw_outputs = raw.get("output_fields")
        if not isinstance(raw_outputs, list) or not raw_outputs:
            raise ValueError("output_fields must be a non-empty list")
        outputs: list[OutputFieldConfig] = []
        seen_aliases: set[str] = set()
        for idx, item in enumerate(raw_outputs):
            if isinstance(item, str):
                col = _require_identifier(item, f"output_fields[{idx}]")
                alias = col
            elif isinstance(item, dict):
                col = _require_identifier(item.get("column"), f"output_fields[{idx}].column")
                alias = _require_identifier(item.get("alias", col), f"output_fields[{idx}].alias")
            else:
                raise ValueError(f"output_fields[{idx}] must be string or object")
            if alias in seen_aliases:
                raise ValueError(f"Duplicate output field alias: {alias}")
            seen_aliases.add(alias)
            outputs.append(OutputFieldConfig(column=col, alias=alias))

        raw_pag = raw.get("pagination") or {}
        if not isinstance(raw_pag, dict):
            raise ValueError("pagination must be an object")
        def_ps = int(raw_pag.get("default_page_size", 50))
        max_ps = int(raw_pag.get("max_page_size", 100))
        if def_ps < 1 or max_ps < def_ps or max_ps > 1000:
            raise ValueError("Invalid pagination page_size bounds")
        pagination = PaginationConfig(
            enabled=bool(raw_pag.get("enabled", True)),
            default_page_size=def_ps,
            max_page_size=max_ps,
            supports_cursor=bool(raw_pag.get("supports_cursor", True)),
        )

        raw_val = raw.get("validation") or {}
        if not isinstance(raw_val, dict):
            raise ValueError("validation must be an object")
        validation = ValidationConfig(
            require_at_least_one_filter=bool(raw_val.get("require_at_least_one_filter", True)),
            reject_unknown_parameters=bool(raw_val.get("reject_unknown_parameters", True)),
            reject_duplicate_parameters=bool(raw_val.get("reject_duplicate_parameters", True)),
        )

        raw_order = raw.get("order_by")
        if not isinstance(raw_order, list) or not raw_order:
            raise ValueError("order_by must be a non-empty list for deterministic pagination")
        orders: list[OrderByConfig] = []
        seen_order_cols: set[str] = set()
        for idx, item in enumerate(raw_order):
            if not isinstance(item, dict):
                raise ValueError(f"order_by[{idx}] must be an object")
            col = _require_identifier(item.get("column"), f"order_by[{idx}].column")
            if col in seen_order_cols:
                raise ValueError(f"Duplicate order_by column: {col}")
            seen_order_cols.add(col)
            direction = str(item.get("direction", "asc")).lower()
            if direction not in VALID_DIRECTIONS:
                raise ValueError(f"Invalid sort direction {direction!r} on order_by[{idx}]")
            orders.append(OrderByConfig(column=col, direction=direction))

        return cls(
            config_version=1,
            source_name=source_name,
            endpoint=endpoint,
            alias_endpoints=tuple(aliases),
            db_schema=db_schema,
            db_table=db_table,
            input_parameters=tuple(inputs),
            output_fields=tuple(outputs),
            pagination=pagination,
            validation=validation,
            order_by=tuple(orders),
        )

    @classmethod
    def from_file(cls, path: Path) -> SourceConfig:
        if not path.is_file():
            raise ValueError(f"Config file not found: {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in config file: {exc.msg}") from None
        return cls.from_dict(data)


def parse_auth_tokens(raw: str | None) -> tuple[str, ...]:
    """Parse AUTH_TOKENS JSON array with fail-closed validation."""
    if raw is None or not raw.strip():
        raise ValueError("Missing required environment variable: AUTH_TOKENS")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError("AUTH_TOKENS must be a valid JSON array of token strings") from None
    if not isinstance(parsed, list) or not parsed:
        raise ValueError("AUTH_TOKENS must be a non-empty JSON array")
    tokens: list[str] = []
    for idx, item in enumerate(parsed):
        if not isinstance(item, str) or len(item) < MIN_TOKEN_LENGTH or not is_valid_bearer_token_syntax(item):
            raise ValueError(
                f"AUTH_TOKENS[{idx}] must be an ASCII Bearer token string of length >= {MIN_TOKEN_LENGTH}"
            )
        tokens.append(item)
    return tuple(tokens)


def _read_req(env: Mapping[str, str], name: str, *, strip: bool = True) -> str:
    raw = env.get(name)
    if raw is None:
        raise ValueError(f"Missing required environment variable: {name}")
    val = raw.strip() if strip else raw
    if not val or not val.strip():
        raise ValueError(f"Environment variable must not be empty: {name}")
    return val


def _read_int(env: Mapping[str, str], name: str, default: int, *, min_val: int, max_val: int | None = None) -> int:
    raw = env.get(name)
    val = default if raw is None or not raw.strip() else int(raw.strip())
    if val < min_val or (max_val is not None and val > max_val):
        raise ValueError(f"{name} out of valid range")
    return val


def _read_pos_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    val = float(default) if raw is None or not raw.strip() else float(raw.strip())
    if not math.isfinite(val) or val <= 0:
        raise ValueError(f"{name} must be positive")
    return val


@dataclass(frozen=True)
class RuntimeSettings:
    """Validated ENV configuration for synthetic-query-api (never leaks secrets in repr)."""

    service_mode: str
    auth_tokens: tuple[str, ...] = field(repr=False)
    config_path: Path | None
    db_host: str = ""
    db_port: int = 5432
    db_name: str = ""
    db_user: str = ""
    db_password: str = field(default="", repr=False)
    db_pool_min_size: int = 2
    db_pool_max_size: int = 10
    db_pool_timeout: float = 5.0
    db_connect_timeout: int = 5
    db_statement_timeout_ms: int = 10000
    log_level: str = "INFO"
    # Optional batch mode settings (when SERVICE_MODE=batch in the same IN image)
    s3_endpoint_url: str = ""
    s3_region: str = "us-east-1"
    s3_access_key: str = field(default="", repr=False)
    s3_secret_key: str = field(default="", repr=False)
    s3_bucket: str = ""
    batch_dataset: str = ""
    batch_stream_chunk_bytes: int = 65536

    def __repr__(self) -> str:
        return (
            f"RuntimeSettings(service_mode={self.service_mode!r}, token_count={len(self.auth_tokens)}, "
            f"config_path={str(self.config_path)!r}, db_host={self.db_host!r}, db_port={self.db_port!r}, "
            f"db_name={self.db_name!r}, db_user={self.db_user!r}, db_password='***', "
            f"log_level={self.log_level!r})"
        )

    def safe_summary(self) -> dict[str, Any]:
        return {
            "service_mode": self.service_mode,
            "token_count": len(self.auth_tokens),
            "config_path": str(self.config_path) if self.config_path else None,
            "db_host": self.db_host,
            "db_port": self.db_port,
            "db_name": self.db_name,
            "db_user": self.db_user,
            "db_pool_min_size": self.db_pool_min_size,
            "db_pool_max_size": self.db_pool_max_size,
            "db_statement_timeout_ms": self.db_statement_timeout_ms,
            "log_level": self.log_level,
        }

    def psycopg_connection_kwargs(self) -> dict[str, Any]:
        options = f"-c statement_timeout={self.db_statement_timeout_ms} -c default_transaction_read_only=on"
        return {
            "host": self.db_host,
            "port": self.db_port,
            "dbname": self.db_name,
            "user": self.db_user,
            "password": self.db_password,
            "connect_timeout": self.db_connect_timeout,
            "options": options,
        }

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> RuntimeSettings:
        env = os.environ if environ is None else environ
        mode = (env.get("SERVICE_MODE") or "query").strip().lower()
        if mode not in VALID_SERVICE_MODES:
            raise ValueError(f"Invalid SERVICE_MODE: {mode!r} (expected 'query' or 'batch')")
        tokens = parse_auth_tokens(env.get("AUTH_TOKENS"))
        log_level = (env.get("LOG_LEVEL") or "INFO").strip().upper()
        if log_level not in VALID_LOG_LEVELS:
            raise ValueError(f"Invalid LOG_LEVEL: {log_level!r}")

        if mode == "query":
            cfg_path = Path(_read_req(env, "CONFIG_PATH"))
            pool_min = _read_int(env, "DB_POOL_MIN_SIZE", 2, min_val=1)
            pool_max = _read_int(env, "DB_POOL_MAX_SIZE", 10, min_val=1)
            if pool_max < pool_min:
                raise ValueError("DB_POOL_MAX_SIZE must be >= DB_POOL_MIN_SIZE")
            return cls(
                service_mode="query",
                auth_tokens=tokens,
                config_path=cfg_path,
                db_host=_read_req(env, "DB_HOST"),
                db_port=_read_int(env, "DB_PORT", 5432, min_val=1, max_val=65535),
                db_name=_read_req(env, "DB_NAME"),
                db_user=_read_req(env, "DB_USER"),
                db_password=_read_req(env, "DB_PASSWORD", strip=False),
                db_pool_min_size=pool_min,
                db_pool_max_size=pool_max,
                db_pool_timeout=_read_pos_float(env, "DB_POOL_TIMEOUT", 5.0),
                db_connect_timeout=_read_int(env, "DB_CONNECT_TIMEOUT", 5, min_val=1),
                db_statement_timeout_ms=_read_int(env, "DB_STATEMENT_TIMEOUT_MS", 10000, min_val=100),
                log_level=log_level,
            )

        # SERVICE_MODE=batch (optional HTTP batch adapter inside same IN image)
        return cls(
            service_mode="batch",
            auth_tokens=tokens,
            config_path=None,
            log_level=log_level,
            s3_endpoint_url=_read_req(env, "S3_ENDPOINT_URL"),
            s3_region=(env.get("S3_REGION") or "us-east-1").strip(),
            s3_access_key=_read_req(env, "S3_ACCESS_KEY", strip=False),
            s3_secret_key=_read_req(env, "S3_SECRET_KEY", strip=False),
            s3_bucket=_read_req(env, "S3_BUCKET"),
            batch_dataset=_require_identifier(_read_req(env, "BATCH_DATASET"), "BATCH_DATASET"),
            batch_stream_chunk_bytes=_read_int(env, "BATCH_STREAM_CHUNK_BYTES", 65536, min_val=4096, max_val=4194304),
        )
