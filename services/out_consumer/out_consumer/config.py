"""Configuration and secret masking for OUT Consumer and optional OUT PostgreSQL persistence."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import math
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit

VALID_LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"})
MIN_BEARER_TOKEN_LENGTH = 32
BEARER_TOKEN_RE = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")
TRUTHY_FLAGS = frozenset({"true", "1", "yes"})
FALSY_FLAGS = frozenset({"", "false", "0", "no"})
LOCAL_HTTP_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "node-gateway"})


def is_valid_bearer_token_syntax(value: str) -> bool:
    return bool(value) and value.isascii() and BEARER_TOKEN_RE.fullmatch(value) is not None


def _read_bool(environ: Mapping[str, str], name: str, default: bool) -> bool:
    raw = environ.get(name)
    if raw is None:
        return default
    norm = raw.strip().lower()
    if norm in TRUTHY_FLAGS:
        return True
    if norm in FALSY_FLAGS:
        return False
    raise ValueError(f"Invalid boolean for {name}: expected true or false")


def _read_int(
    environ: Mapping[str, str],
    name: str,
    default: int,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    raw = environ.get(name)
    if raw is None or not raw.strip():
        val = default
    else:
        try:
            val = int(raw.strip())
        except ValueError as exc:
            raise ValueError(f"Invalid integer for {name}") from exc
    if val < min_value or (max_value is not None and val > max_value):
        raise ValueError(f"{name} is out of supported range")
    return val


def _read_positive_float(environ: Mapping[str, str], name: str, default: float) -> float:
    raw = environ.get(name)
    if raw is None or not raw.strip():
        val = float(default)
    else:
        try:
            val = float(raw.strip())
        except ValueError as exc:
            raise ValueError(f"Invalid number for {name}") from exc
    if not math.isfinite(val) or val <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return val


def _read_log_level(environ: Mapping[str, str], name: str = "LOG_LEVEL", default: str = "INFO") -> str:
    raw = environ.get(name)
    level = default if raw is None or not raw.strip() else raw.strip().upper()
    if level not in VALID_LOG_LEVELS:
        allowed = ", ".join(sorted(VALID_LOG_LEVELS))
        raise ValueError(f"Invalid {name}: expected one of {allowed}")
    return level


def _default_sql_dir() -> Path:
    container_dir = Path("/app/sql/out_init")
    if container_dir.is_dir():
        return container_dir
    return Path(__file__).resolve().parents[3] / "database" / "out_init"


@dataclass(frozen=True)
class OutDatabaseSettings:
    """Independent receiver PostgreSQL settings (required ONLY when OUT_PERSISTENCE_ENABLED=true)."""

    host: str
    port: int
    dbname: str
    user: str
    password: str = field(repr=False)
    connect_timeout: int = 5
    statement_timeout_ms: int = 120000
    sql_dir: Path = field(default_factory=_default_sql_dir)

    def __repr__(self) -> str:
        return (
            "OutDatabaseSettings("
            f"host={self.host!r}, port={self.port!r}, dbname={self.dbname!r}, "
            f"user={self.user!r}, password='***', connect_timeout={self.connect_timeout!r})"
        )

    def psycopg_connect_kwargs(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "dbname": self.dbname,
            "user": self.user,
            "password": self.password,
            "connect_timeout": self.connect_timeout,
            "options": f"-c statement_timeout={self.statement_timeout_ms}",
        }

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> OutDatabaseSettings:
        """Strictly load OUT_DB_* credentials; NEVER falls back to Source POSTGRES_* env vars."""
        def _req(name: str, *, strip: bool = True) -> str:
            raw = environ.get(name)
            if raw is None:
                raise ValueError(f"Missing required OUT database variable: {name}")
            val = raw.strip() if strip else raw
            if not val or not val.strip():
                raise ValueError(f"OUT database variable must not be empty: {name}")
            return val

        raw_sql = (environ.get("OUT_SQL_DIR") or "").strip()
        sql_dir = Path(raw_sql) if raw_sql else _default_sql_dir()
        return cls(
            host=_req("OUT_DB_HOST"),
            port=_read_int(environ, "OUT_DB_PORT", 5432, min_value=1, max_value=65535),
            dbname=_req("OUT_DB_NAME"),
            user=_req("OUT_DB_USER"),
            password=_req("OUT_DB_PASSWORD", strip=False),
            connect_timeout=_read_int(environ, "OUT_DB_CONNECT_TIMEOUT", 5, min_value=1, max_value=60),
            statement_timeout_ms=_read_int(
                environ, "OUT_DB_STATEMENT_TIMEOUT_MS", 120000, min_value=1000, max_value=3600000
            ),
            sql_dir=sql_dir,
        )


@dataclass(frozen=True)
class OutSettings:
    """Validated OUT Consumer settings (Gateway-only access + optional OUT DB persistence)."""

    gateway_url: str
    gateway_bearer_token: str | None = field(default=None, repr=False)
    data_dir: Path = Path("out_data")
    allow_insecure_http: bool = False
    connect_timeout: float = 5.0
    query_timeout: float = 15.0
    metadata_timeout: float = 15.0
    download_read_timeout: float = 60.0
    download_total_timeout: float = 1800.0
    download_chunk_bytes: int = 65536
    max_retries: int = 3
    retry_backoff_seconds: float = 1.0
    max_pages: int = 10000
    max_records: int = 1000000
    persistence_enabled: bool = False
    db: OutDatabaseSettings | None = None
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        parsed = urlsplit(self.gateway_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Invalid OUT_GATEWAY_URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("OUT_GATEWAY_URL must not contain credentials, query strings, or fragments")
        if (
            parsed.scheme == "http"
            and parsed.hostname.lower() not in LOCAL_HTTP_HOSTS
            and not self.allow_insecure_http
        ):
            raise ValueError(
                "Remote OUT_GATEWAY_URL must use https:// (set OUT_ALLOW_INSECURE_HTTP=true only on an explicitly trusted transport)"
            )
        if self.gateway_bearer_token is not None:
            if len(self.gateway_bearer_token) < MIN_BEARER_TOKEN_LENGTH:
                raise ValueError(
                    f"OUT_GATEWAY_BEARER_TOKEN must be at least {MIN_BEARER_TOKEN_LENGTH} characters long"
                )
            if not is_valid_bearer_token_syntax(self.gateway_bearer_token):
                raise ValueError("OUT_GATEWAY_BEARER_TOKEN must contain only valid ASCII Bearer token characters")
        if self.download_total_timeout < self.download_read_timeout:
            raise ValueError("OUT_DOWNLOAD_TOTAL_TIMEOUT must be >= OUT_DOWNLOAD_READ_TIMEOUT")
        if self.persistence_enabled and self.db is None:
            raise ValueError("OUT database settings are required when OUT_PERSISTENCE_ENABLED=true")

    def __repr__(self) -> str:
        return (
            "OutSettings("
            f"gateway_url={self.gateway_url!r}, "
            "gateway_bearer_token='***', "
            f"data_dir={str(self.data_dir)!r}, "
            f"persistence_enabled={self.persistence_enabled!r}, "
            f"db={self.db!r}, log_level={self.log_level!r})"
        )

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        require_gateway_token: bool = True,
        require_persistence: bool = False,
    ) -> OutSettings:
        env = os.environ if environ is None else environ
        raw_url = (env.get("OUT_GATEWAY_URL") or "http://127.0.0.1:8088").strip().rstrip("/")
        raw_token = env.get("OUT_GATEWAY_BEARER_TOKEN")
        if require_gateway_token:
            if not raw_token:
                raise ValueError("Missing required environment variable: OUT_GATEWAY_BEARER_TOKEN")
            token: str | None = raw_token
        else:
            token = raw_token if raw_token else None

        raw_data_dir = (env.get("OUT_DATA_DIR") or "./out_data").strip()
        persistence_enabled = _read_bool(env, "OUT_PERSISTENCE_ENABLED", False)
        if require_persistence and not persistence_enabled:
            raise ValueError("OUT_PERSISTENCE_ENABLED must be set to true for database persistence commands")

        db_settings = OutDatabaseSettings.from_env(env) if persistence_enabled else None

        return cls(
            gateway_url=raw_url,
            gateway_bearer_token=token,
            data_dir=Path(raw_data_dir),
            allow_insecure_http=_read_bool(env, "OUT_ALLOW_INSECURE_HTTP", False),
            connect_timeout=_read_positive_float(env, "OUT_CONNECT_TIMEOUT", 5.0),
            query_timeout=_read_positive_float(env, "OUT_QUERY_TIMEOUT", 15.0),
            metadata_timeout=_read_positive_float(env, "OUT_METADATA_TIMEOUT", 15.0),
            download_read_timeout=_read_positive_float(env, "OUT_DOWNLOAD_READ_TIMEOUT", 60.0),
            download_total_timeout=_read_positive_float(env, "OUT_DOWNLOAD_TOTAL_TIMEOUT", 1800.0),
            download_chunk_bytes=_read_int(
                env, "OUT_DOWNLOAD_CHUNK_BYTES", 65536, min_value=4096, max_value=1024 * 1024
            ),
            max_retries=_read_int(env, "OUT_MAX_RETRIES", 3, min_value=0, max_value=10),
            retry_backoff_seconds=_read_positive_float(env, "OUT_RETRY_BACKOFF_SECONDS", 1.0),
            max_pages=_read_int(env, "OUT_MAX_PAGES", 10000, min_value=1, max_value=1000000),
            max_records=_read_int(env, "OUT_MAX_RECORDS", 1000000, min_value=1, max_value=50000000),
            persistence_enabled=persistence_enabled,
            db=db_settings,
            log_level=_read_log_level(env, "LOG_LEVEL", "INFO"),
        )
