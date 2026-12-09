"""Environment-driven configuration for the BHXH Query API service."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import math
import os
import re
from typing import Any

VALID_LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"})
MIN_BEARER_TOKEN_LENGTH = 32
BEARER_TOKEN_RE = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")


def is_valid_bearer_token_syntax(value: str) -> bool:
    """Return True if value matches RFC 6750 ASCII Bearer token syntax."""
    return bool(value) and value.isascii() and BEARER_TOKEN_RE.fullmatch(value) is not None


def _read_required_str(environ: Mapping[str, str], name: str, *, strip: bool = True) -> str:
    """Read a required non-empty environment variable."""
    raw = environ.get(name)
    if raw is None:
        raise ValueError(f"Missing required environment variable: {name}")
    value = raw.strip() if strip else raw
    if not value or not value.strip():
        raise ValueError(f"Environment variable must not be empty: {name}")
    return value


def _read_bearer_token(environ: Mapping[str, str], name: str = "BHXH_API_BEARER_TOKEN") -> str:
    """Read and strictly validate the static ASCII API Bearer token."""
    raw = environ.get(name)
    if raw is None or not raw:
        raise ValueError(f"Missing required environment variable: {name}")
    if len(raw) < MIN_BEARER_TOKEN_LENGTH:
        raise ValueError(f"{name} must be at least {MIN_BEARER_TOKEN_LENGTH} characters long")
    if not is_valid_bearer_token_syntax(raw):
        raise ValueError(f"{name} must contain only valid ASCII Bearer token characters")
    return raw


def _read_int(
    environ: Mapping[str, str],
    name: str,
    default: int,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    """Read and validate an integer environment variable."""
    raw = environ.get(name)
    if raw is None or not raw.strip():
        value = default
    else:
        text = raw.strip()
        try:
            value = int(text)
        except ValueError as exc:
            raise ValueError(f"Invalid integer for {name}") from exc

    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}")
    return value


def _read_positive_float(environ: Mapping[str, str], name: str, default: float) -> float:
    """Read and validate a finite positive float environment variable."""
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
    """Read and validate a standard Python logging level name."""
    raw = environ.get(name)
    level = default if raw is None or not raw.strip() else raw.strip().upper()
    if level not in VALID_LOG_LEVELS:
        allowed = ", ".join(sorted(VALID_LOG_LEVELS))
        raise ValueError(f"Invalid {name}: expected one of {allowed}")
    return level


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for BHXH Query API."""

    postgres_host: str
    postgres_port: int
    postgres_db: str
    postgres_user: str
    postgres_password: str = field(repr=False)
    bhxh_api_bearer_token: str = field(repr=False)
    db_pool_min_size: int = 2
    db_pool_max_size: int = 10
    db_pool_timeout: float = 5.0
    db_connect_timeout: int = 5
    db_statement_timeout_ms: int = 5000
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        if not self.postgres_host or not self.postgres_host.strip():
            raise ValueError("POSTGRES_HOST must not be empty")
        if isinstance(self.postgres_port, bool) or not isinstance(self.postgres_port, int) or not (1 <= self.postgres_port <= 65535):
            raise ValueError("POSTGRES_PORT must be between 1 and 65535")
        if not self.postgres_db or not self.postgres_db.strip():
            raise ValueError("POSTGRES_DB must not be empty")
        if not self.postgres_user or not self.postgres_user.strip():
            raise ValueError("POSTGRES_USER must not be empty")
        if not self.postgres_password or not self.postgres_password.strip():
            raise ValueError("POSTGRES_PASSWORD must not be empty")
        if not self.bhxh_api_bearer_token or len(self.bhxh_api_bearer_token) < MIN_BEARER_TOKEN_LENGTH:
            raise ValueError(f"BHXH_API_BEARER_TOKEN must be at least {MIN_BEARER_TOKEN_LENGTH} characters long")
        if not is_valid_bearer_token_syntax(self.bhxh_api_bearer_token):
            raise ValueError("BHXH_API_BEARER_TOKEN must contain only valid ASCII Bearer token characters")
        if isinstance(self.db_pool_min_size, bool) or not isinstance(self.db_pool_min_size, int) or self.db_pool_min_size < 1:
            raise ValueError("DB_POOL_MIN_SIZE must be >= 1")
        if isinstance(self.db_pool_max_size, bool) or not isinstance(self.db_pool_max_size, int) or self.db_pool_max_size < 1:
            raise ValueError("DB_POOL_MAX_SIZE must be >= 1")
        if self.db_pool_max_size < self.db_pool_min_size:
            raise ValueError("DB_POOL_MAX_SIZE must be >= DB_POOL_MIN_SIZE")
        if not math.isfinite(self.db_pool_timeout) or self.db_pool_timeout <= 0:
            raise ValueError("DB_POOL_TIMEOUT must be > 0")
        if isinstance(self.db_connect_timeout, bool) or not isinstance(self.db_connect_timeout, int) or self.db_connect_timeout < 1:
            raise ValueError("DB_CONNECT_TIMEOUT must be >= 1")
        if isinstance(self.db_statement_timeout_ms, bool) or not isinstance(self.db_statement_timeout_ms, int) or self.db_statement_timeout_ms < 1:
            raise ValueError("DB_STATEMENT_TIMEOUT_MS must be >= 1")
        if self.log_level not in VALID_LOG_LEVELS:
            allowed = ", ".join(sorted(VALID_LOG_LEVELS))
            raise ValueError(f"Invalid LOG_LEVEL: expected one of {allowed}")

    def __repr__(self) -> str:
        """Return a safe string representation without exposing secrets."""
        return (
            "Settings("
            f"postgres_host={self.postgres_host!r}, "
            f"postgres_port={self.postgres_port!r}, "
            f"postgres_db={self.postgres_db!r}, "
            f"postgres_user={self.postgres_user!r}, "
            "postgres_password='***', "
            "bhxh_api_bearer_token='***', "
            f"db_pool_min_size={self.db_pool_min_size!r}, "
            f"db_pool_max_size={self.db_pool_max_size!r}, "
            f"db_pool_timeout={self.db_pool_timeout!r}, "
            f"db_connect_timeout={self.db_connect_timeout!r}, "
            f"db_statement_timeout_ms={self.db_statement_timeout_ms!r}, "
            f"log_level={self.log_level!r})"
        )

    def safe_summary(self) -> dict[str, Any]:
        """Return non-sensitive settings suitable for structured logging."""
        return {
            "postgres_host": self.postgres_host,
            "postgres_port": self.postgres_port,
            "postgres_db": self.postgres_db,
            "postgres_user": self.postgres_user,
            "db_pool_min_size": self.db_pool_min_size,
            "db_pool_max_size": self.db_pool_max_size,
            "db_pool_timeout": self.db_pool_timeout,
            "db_connect_timeout": self.db_connect_timeout,
            "db_statement_timeout_ms": self.db_statement_timeout_ms,
            "log_level": self.log_level,
        }

    def psycopg_connection_kwargs(self) -> dict[str, Any]:
        """Build Psycopg keyword parameters without interpolating secrets into a DSN."""
        options = (
            f"-c statement_timeout={self.db_statement_timeout_ms} "
            "-c default_transaction_read_only=on"
        )
        return {
            "host": self.postgres_host,
            "port": self.postgres_port,
            "dbname": self.postgres_db,
            "user": self.postgres_user,
            "password": self.postgres_password,
            "connect_timeout": self.db_connect_timeout,
            "options": options,
        }

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        """Load and validate Settings strictly from environment variables."""
        env = os.environ if environ is None else environ
        return cls(
            postgres_host=_read_required_str(env, "POSTGRES_HOST"),
            postgres_port=_read_int(env, "POSTGRES_PORT", 5432, min_value=1, max_value=65535),
            postgres_db=_read_required_str(env, "POSTGRES_DB"),
            postgres_user=_read_required_str(env, "POSTGRES_USER"),
            postgres_password=_read_required_str(env, "POSTGRES_PASSWORD", strip=False),
            bhxh_api_bearer_token=_read_bearer_token(env, "BHXH_API_BEARER_TOKEN"),
            db_pool_min_size=_read_int(env, "DB_POOL_MIN_SIZE", 2, min_value=1),
            db_pool_max_size=_read_int(env, "DB_POOL_MAX_SIZE", 10, min_value=1),
            db_pool_timeout=_read_positive_float(env, "DB_POOL_TIMEOUT", 5.0),
            db_connect_timeout=_read_int(env, "DB_CONNECT_TIMEOUT", 5, min_value=1),
            db_statement_timeout_ms=_read_int(env, "DB_STATEMENT_TIMEOUT_MS", 5000, min_value=1),
            log_level=_read_log_level(env, "LOG_LEVEL", "INFO"),
        )
