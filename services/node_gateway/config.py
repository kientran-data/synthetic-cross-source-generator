"""Environment configuration and secret masking for the NODE Gateway service."""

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


def is_valid_bearer_token_syntax(value: str) -> bool:
    """Return True if value matches RFC 6750 ASCII Bearer token syntax."""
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


def _read_bearer_token(environ: Mapping[str, str], name: str) -> str:
    raw = environ.get(name)
    if raw is None or not raw:
        raise ValueError(f"Missing required environment variable: {name}")
    if len(raw) < MIN_BEARER_TOKEN_LENGTH:
        raise ValueError(f"{name} must be at least {MIN_BEARER_TOKEN_LENGTH} characters long")
    if not is_valid_bearer_token_syntax(raw):
        raise ValueError(f"{name} must contain only valid ASCII Bearer token characters")
    return raw


def _read_base_url(environ: Mapping[str, str], name: str, default: str) -> str:
    raw = environ.get(name)
    value = default if raw is None or not raw.strip() else raw.strip()
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"Invalid upstream base URL for {name}")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError(f"{name} must not contain credentials, query strings, or fragments")
    return value.rstrip("/")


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
class GatewaySettings:
    """Immutable validated settings for NODE Gateway (no database or S3 credentials)."""

    gateway_bearer_token: str = field(repr=False)
    bhxh_bearer_token: str = field(repr=False)
    camera_bearer_token: str = field(repr=False)
    bhxh_base_url: str = "http://bhxh-query-api:8005"
    camera_base_url: str = "http://camera-query-api:8002"
    connect_timeout: float = 3.0
    read_timeout: float = 10.0
    write_timeout: float = 5.0
    pool_timeout: float = 5.0
    total_deadline: float = 15.0
    health_timeout: float = 2.5
    max_connections: int = 100
    max_keepalive_connections: int = 20
    max_response_bytes: int = 10 * 1024 * 1024
    # Feature-flagged batch delivery settings (preserves query-only mode when False)
    batch_enabled: bool = False
    batch_bearer_token: str | None = field(default=None, repr=False)
    batch_base_url: str = "http://batch-api:8006"
    batch_connect_timeout: float = 5.0
    batch_read_timeout: float = 60.0
    batch_total_timeout: float = 1800.0
    batch_stream_chunk_bytes: int = 65536
    batch_max_concurrent_downloads: int = 10
    enable_docs: bool = False
    tls_enabled: bool = False
    tls_certfile: str | None = None
    tls_keyfile: str | None = None
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        required_tokens: list[tuple[str, str]] = [
            ("gateway_bearer_token", "NODE_GATEWAY_BEARER_TOKEN"),
            ("bhxh_bearer_token", "BHXH_API_BEARER_TOKEN"),
            ("camera_bearer_token", "CAMERA_QUERY_V2_BEARER_TOKEN"),
        ]
        if self.batch_enabled:
            required_tokens.append(("batch_bearer_token", "BATCH_API_BEARER_TOKEN"))

        token_values: list[str] = []
        for attr_name, env_name in required_tokens:
            token = getattr(self, attr_name)
            if not token or len(token) < MIN_BEARER_TOKEN_LENGTH:
                raise ValueError(f"{env_name} must be at least {MIN_BEARER_TOKEN_LENGTH} characters long")
            if not is_valid_bearer_token_syntax(token):
                raise ValueError(f"{env_name} must contain only valid ASCII Bearer token characters")
            token_values.append(token)

        if len(set(token_values)) != len(token_values):
            raise ValueError("All configured Gateway and internal backend Bearer tokens must be distinct")

        if self.total_deadline < self.read_timeout:
            raise ValueError("NODE_UPSTREAM_TOTAL_DEADLINE must be >= NODE_UPSTREAM_READ_TIMEOUT")
        if self.max_keepalive_connections > self.max_connections:
            raise ValueError(
                "NODE_UPSTREAM_MAX_KEEPALIVE_CONNECTIONS must be <= NODE_UPSTREAM_MAX_CONNECTIONS"
            )
        if self.batch_total_timeout < self.batch_read_timeout:
            raise ValueError("NODE_BATCH_TOTAL_TIMEOUT must be >= NODE_BATCH_READ_TIMEOUT")
        if not (4096 <= self.batch_stream_chunk_bytes <= 1024 * 1024):
            raise ValueError("NODE_BATCH_STREAM_CHUNK_BYTES must be between 4096 and 1048576")
        if not (1 <= self.batch_max_concurrent_downloads <= 100):
            raise ValueError("NODE_BATCH_MAX_CONCURRENT_DOWNLOADS must be between 1 and 100")

        if self.tls_enabled:
            if not self.tls_certfile or not self.tls_keyfile:
                raise ValueError(
                    "NODE_GATEWAY_TLS_CERTFILE and NODE_GATEWAY_TLS_KEYFILE are required when TLS is enabled"
                )
            if not Path(self.tls_certfile).is_file() or not Path(self.tls_keyfile).is_file():
                raise ValueError("Configured TLS certificate or key file does not exist")

    def __repr__(self) -> str:
        return (
            "GatewaySettings("
            "gateway_bearer_token='***', "
            "bhxh_bearer_token='***', "
            "camera_bearer_token='***', "
            f"batch_enabled={self.batch_enabled!r}, "
            "batch_bearer_token='***', "
            f"connect_timeout={self.connect_timeout!r}, "
            f"read_timeout={self.read_timeout!r}, "
            f"total_deadline={self.total_deadline!r}, "
            f"batch_read_timeout={self.batch_read_timeout!r}, "
            f"batch_total_timeout={self.batch_total_timeout!r}, "
            f"batch_stream_chunk_bytes={self.batch_stream_chunk_bytes!r}, "
            f"batch_max_concurrent_downloads={self.batch_max_concurrent_downloads!r}, "
            f"enable_docs={self.enable_docs!r}, "
            f"tls_enabled={self.tls_enabled!r}, "
            f"log_level={self.log_level!r})"
        )

    def safe_summary(self) -> dict[str, Any]:
        """Return safe startup metadata without tokens or internal URLs."""
        return {
            "connect_timeout": self.connect_timeout,
            "read_timeout": self.read_timeout,
            "write_timeout": self.write_timeout,
            "pool_timeout": self.pool_timeout,
            "total_deadline": self.total_deadline,
            "health_timeout": self.health_timeout,
            "max_connections": self.max_connections,
            "max_keepalive_connections": self.max_keepalive_connections,
            "max_response_bytes": self.max_response_bytes,
            "batch_enabled": self.batch_enabled,
            "batch_connect_timeout": self.batch_connect_timeout,
            "batch_read_timeout": self.batch_read_timeout,
            "batch_total_timeout": self.batch_total_timeout,
            "batch_stream_chunk_bytes": self.batch_stream_chunk_bytes,
            "batch_max_concurrent_downloads": self.batch_max_concurrent_downloads,
            "enable_docs": self.enable_docs,
            "tls_enabled": self.tls_enabled,
            "log_level": self.log_level,
        }

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> GatewaySettings:
        env = os.environ if environ is None else environ
        read_timeout = _read_positive_float(env, "NODE_UPSTREAM_READ_TIMEOUT", 10.0)
        default_deadline = max(15.0, read_timeout + 5.0)
        batch_enabled = _read_bool(env, "NODE_BATCH_ENABLED", False)
        batch_token = _read_bearer_token(env, "BATCH_API_BEARER_TOKEN") if batch_enabled else None
        tls_enabled = _read_bool(env, "NODE_GATEWAY_TLS_ENABLED", False)
        return cls(
            gateway_bearer_token=_read_bearer_token(env, "NODE_GATEWAY_BEARER_TOKEN"),
            bhxh_bearer_token=_read_bearer_token(env, "BHXH_API_BEARER_TOKEN"),
            camera_bearer_token=_read_bearer_token(env, "CAMERA_QUERY_V2_BEARER_TOKEN"),
            bhxh_base_url=_read_base_url(env, "NODE_BHXH_BASE_URL", "http://bhxh-query-api:8005"),
            camera_base_url=_read_base_url(env, "NODE_CAMERA_BASE_URL", "http://camera-query-api:8002"),
            connect_timeout=_read_positive_float(env, "NODE_UPSTREAM_CONNECT_TIMEOUT", 3.0),
            read_timeout=read_timeout,
            write_timeout=_read_positive_float(env, "NODE_UPSTREAM_WRITE_TIMEOUT", 5.0),
            pool_timeout=_read_positive_float(env, "NODE_UPSTREAM_POOL_TIMEOUT", 5.0),
            total_deadline=_read_positive_float(env, "NODE_UPSTREAM_TOTAL_DEADLINE", default_deadline),
            health_timeout=_read_positive_float(env, "NODE_UPSTREAM_HEALTH_TIMEOUT", 2.5),
            max_connections=_read_int(env, "NODE_UPSTREAM_MAX_CONNECTIONS", 100, min_value=1, max_value=1000),
            max_keepalive_connections=_read_int(
                env, "NODE_UPSTREAM_MAX_KEEPALIVE_CONNECTIONS", 20, min_value=0, max_value=1000
            ),
            max_response_bytes=_read_int(
                env,
                "NODE_UPSTREAM_MAX_RESPONSE_BYTES",
                10 * 1024 * 1024,
                min_value=64 * 1024,
                max_value=50 * 1024 * 1024,
            ),
            batch_enabled=batch_enabled,
            batch_bearer_token=batch_token,
            batch_base_url=_read_base_url(env, "NODE_BATCH_BASE_URL", "http://batch-api:8006"),
            batch_connect_timeout=_read_positive_float(env, "NODE_BATCH_CONNECT_TIMEOUT", 5.0),
            batch_read_timeout=_read_positive_float(env, "NODE_BATCH_READ_TIMEOUT", 60.0),
            batch_total_timeout=_read_positive_float(env, "NODE_BATCH_TOTAL_TIMEOUT", 1800.0),
            batch_stream_chunk_bytes=_read_int(
                env, "NODE_BATCH_STREAM_CHUNK_BYTES", 65536, min_value=4096, max_value=1024 * 1024
            ),
            batch_max_concurrent_downloads=_read_int(
                env, "NODE_BATCH_MAX_CONCURRENT_DOWNLOADS", 10, min_value=1, max_value=100
            ),
            enable_docs=_read_bool(env, "NODE_GATEWAY_ENABLE_DOCS", False),
            tls_enabled=tls_enabled,
            tls_certfile=(env.get("NODE_GATEWAY_TLS_CERTFILE") or "").strip() or None,
            tls_keyfile=(env.get("NODE_GATEWAY_TLS_KEYFILE") or "").strip() or None,
            log_level=_read_log_level(env, "LOG_LEVEL", "INFO"),
        )
