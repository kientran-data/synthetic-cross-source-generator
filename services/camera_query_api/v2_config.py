"""Environment configuration and feature flag for Camera Query API v2."""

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
TRUTHY_FLAGS = frozenset({"true", "1", "yes"})
FALSY_FLAGS = frozenset({"", "false", "0", "no"})


def is_v2_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """Parse CAMERA_QUERY_V2_ENABLED (defaults to False to preserve legacy behavior)."""
    env = os.environ if environ is None else environ
    raw = env.get("CAMERA_QUERY_V2_ENABLED")
    if raw is None:
        return False
    normalized = raw.strip().lower()
    if normalized in TRUTHY_FLAGS:
        return True
    if normalized in FALSY_FLAGS:
        return False
    raise ValueError("Invalid CAMERA_QUERY_V2_ENABLED: expected true or false")


def is_valid_bearer_token_syntax(value: str) -> bool:
    """Return True if value matches RFC 6750 ASCII Bearer token syntax."""
    return bool(value) and value.isascii() and BEARER_TOKEN_RE.fullmatch(value) is not None


def _read_required_str(environ: Mapping[str, str], name: str, *, strip: bool = True) -> str:
    raw = environ.get(name)
    if raw is None:
        raise ValueError(f"Missing required environment variable: {name}")
    value = raw.strip() if strip else raw
    if not value or not value.strip():
        raise ValueError(f"Environment variable must not be empty: {name}")
    return value


def _read_bearer_token(
    environ: Mapping[str, str],
    name: str = "CAMERA_QUERY_V2_BEARER_TOKEN",
) -> str:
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


@dataclass(frozen=True)
class CameraV2Settings:
    """Immutable runtime settings for Camera Query API v2 (required only when v2 is enabled)."""

    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str = field(repr=False)
    bearer_token: str = field(repr=False)
    pool_min_size: int = 2
    pool_max_size: int = 10
    pool_timeout: float = 5.0
    connect_timeout: int = 5
    statement_timeout_ms: int = 5000
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        if not self.db_host or not self.db_host.strip():
            raise ValueError("CAMERA_QUERY_V2_DB_HOST must not be empty")
        if isinstance(self.db_port, bool) or not isinstance(self.db_port, int) or not (1 <= self.db_port <= 65535):
            raise ValueError("CAMERA_QUERY_V2_DB_PORT must be between 1 and 65535")
        if not self.db_name or not self.db_name.strip():
            raise ValueError("CAMERA_QUERY_V2_DB_NAME must not be empty")
        if not self.db_user or not self.db_user.strip():
            raise ValueError("CAMERA_QUERY_V2_DB_USER must not be empty")
        if not self.db_password or not self.db_password.strip():
            raise ValueError("CAMERA_QUERY_V2_DB_PASSWORD must not be empty")
        if not self.bearer_token or len(self.bearer_token) < MIN_BEARER_TOKEN_LENGTH:
            raise ValueError(f"CAMERA_QUERY_V2_BEARER_TOKEN must be at least {MIN_BEARER_TOKEN_LENGTH} characters long")
        if not is_valid_bearer_token_syntax(self.bearer_token):
            raise ValueError("CAMERA_QUERY_V2_BEARER_TOKEN must contain only valid ASCII Bearer token characters")
        if isinstance(self.pool_min_size, bool) or not isinstance(self.pool_min_size, int) or self.pool_min_size < 1:
            raise ValueError("CAMERA_QUERY_V2_POOL_MIN_SIZE must be >= 1")
        if isinstance(self.pool_max_size, bool) or not isinstance(self.pool_max_size, int) or self.pool_max_size < 1:
            raise ValueError("CAMERA_QUERY_V2_POOL_MAX_SIZE must be >= 1")
        if self.pool_max_size < self.pool_min_size:
            raise ValueError("CAMERA_QUERY_V2_POOL_MAX_SIZE must be >= CAMERA_QUERY_V2_POOL_MIN_SIZE")
        if not math.isfinite(self.pool_timeout) or self.pool_timeout <= 0:
            raise ValueError("CAMERA_QUERY_V2_POOL_TIMEOUT must be > 0")
        if isinstance(self.connect_timeout, bool) or not isinstance(self.connect_timeout, int) or self.connect_timeout < 1:
            raise ValueError("CAMERA_QUERY_V2_CONNECT_TIMEOUT must be >= 1")
        if isinstance(self.statement_timeout_ms, bool) or not isinstance(self.statement_timeout_ms, int) or self.statement_timeout_ms < 1:
            raise ValueError("CAMERA_QUERY_V2_STATEMENT_TIMEOUT_MS must be >= 1")
        if self.log_level not in VALID_LOG_LEVELS:
            allowed = ", ".join(sorted(VALID_LOG_LEVELS))
            raise ValueError(f"Invalid LOG_LEVEL: expected one of {allowed}")

    def __repr__(self) -> str:
        """Return safe representation with credentials masked."""
        return (
            "CameraV2Settings("
            f"db_host={self.db_host!r}, "
            f"db_port={self.db_port!r}, "
            f"db_name={self.db_name!r}, "
            f"db_user={self.db_user!r}, "
            "db_password='***', "
            "bearer_token='***', "
            f"pool_min_size={self.pool_min_size!r}, "
            f"pool_max_size={self.pool_max_size!r}, "
            f"pool_timeout={self.pool_timeout!r}, "
            f"connect_timeout={self.connect_timeout!r}, "
            f"statement_timeout_ms={self.statement_timeout_ms!r}, "
            f"log_level={self.log_level!r})"
        )

    def safe_summary(self) -> dict[str, Any]:
        """Return non-sensitive config dictionary safe for structured logs."""
        return {
            "db_host": self.db_host,
            "db_port": self.db_port,
            "db_name": self.db_name,
            "db_user": self.db_user,
            "pool_min_size": self.pool_min_size,
            "pool_max_size": self.pool_max_size,
            "pool_timeout": self.pool_timeout,
            "connect_timeout": self.connect_timeout,
            "statement_timeout_ms": self.statement_timeout_ms,
            "log_level": self.log_level,
        }

    def psycopg_connection_kwargs(self) -> dict[str, Any]:
        """Construct Psycopg keyword arguments without interpolating secrets into DSN strings."""
        options = (
            f"-c statement_timeout={self.statement_timeout_ms} "
            "-c default_transaction_read_only=on"
        )
        return {
            "host": self.db_host,
            "port": self.db_port,
            "dbname": self.db_name,
            "user": self.db_user,
            "password": self.db_password,
            "connect_timeout": self.connect_timeout,
            "options": options,
        }

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> CameraV2Settings:
        """Load and validate explicit v2 environment settings without inheriting legacy credentials."""
        env = os.environ if environ is None else environ
        return cls(
            db_host=_read_required_str(env, "CAMERA_QUERY_V2_DB_HOST"),
            db_port=_read_int(env, "CAMERA_QUERY_V2_DB_PORT", 5432, min_value=1, max_value=65535),
            db_name=_read_required_str(env, "CAMERA_QUERY_V2_DB_NAME"),
            db_user=_read_required_str(env, "CAMERA_QUERY_V2_DB_USER"),
            db_password=_read_required_str(env, "CAMERA_QUERY_V2_DB_PASSWORD", strip=False),
            bearer_token=_read_bearer_token(env, "CAMERA_QUERY_V2_BEARER_TOKEN"),
            pool_min_size=_read_int(env, "CAMERA_QUERY_V2_POOL_MIN_SIZE", 2, min_value=1),
            pool_max_size=_read_int(env, "CAMERA_QUERY_V2_POOL_MAX_SIZE", 10, min_value=1),
            pool_timeout=_read_positive_float(env, "CAMERA_QUERY_V2_POOL_TIMEOUT", 5.0),
            connect_timeout=_read_int(env, "CAMERA_QUERY_V2_CONNECT_TIMEOUT", 5, min_value=1),
            statement_timeout_ms=_read_int(env, "CAMERA_QUERY_V2_STATEMENT_TIMEOUT_MS", 5000, min_value=1),
            log_level=_read_log_level(env, "LOG_LEVEL", "INFO"),
        )
