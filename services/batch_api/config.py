"""Environment configuration and secret masking for Batch Delivery API."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import os
import re
from typing import Any
from urllib.parse import urlsplit

VALID_LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"})
VALID_ADDRESSING_STYLES = frozenset({"path", "virtual", "auto"})
MIN_BEARER_TOKEN_LENGTH = 32
BEARER_TOKEN_RE = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")
BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")


def is_valid_bearer_token_syntax(value: str) -> bool:
    """Return True if value matches RFC 6750 ASCII Bearer token syntax."""
    return bool(value) and value.isascii() and BEARER_TOKEN_RE.fullmatch(value) is not None


def _read_required_str(environ: Mapping[str, str], name: str, *, strip: bool = True) -> str:
    raw = environ.get(name)
    if raw is None:
        raise ValueError(f"Missing required environment variable: {name}")
    val = raw.strip() if strip else raw
    if not val or not val.strip():
        raise ValueError(f"Environment variable must not be empty: {name}")
    return val


def _read_bearer_token(environ: Mapping[str, str], name: str = "BATCH_API_BEARER_TOKEN") -> str:
    raw = environ.get(name)
    if raw is None or not raw:
        raise ValueError(f"Missing required environment variable: {name}")
    if len(raw) < MIN_BEARER_TOKEN_LENGTH:
        raise ValueError(f"{name} must be at least {MIN_BEARER_TOKEN_LENGTH} characters long")
    if not is_valid_bearer_token_syntax(raw):
        raise ValueError(f"{name} must contain only valid ASCII Bearer token characters")
    return raw


def _read_bucket(environ: Mapping[str, str], name: str, default: str) -> str:
    raw = environ.get(name)
    val = default if raw is None or not raw.strip() else raw.strip()
    if not BUCKET_RE.fullmatch(val):
        raise ValueError(f"Invalid S3 bucket name in {name}")
    return val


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


def _read_log_level(environ: Mapping[str, str], name: str = "LOG_LEVEL", default: str = "INFO") -> str:
    raw = environ.get(name)
    level = default if raw is None or not raw.strip() else raw.strip().upper()
    if level not in VALID_LOG_LEVELS:
        allowed = ", ".join(sorted(VALID_LOG_LEVELS))
        raise ValueError(f"Invalid {name}: expected one of {allowed}")
    return level


@dataclass(frozen=True)
class BatchApiSettings:
    """Immutable validated runtime settings for Batch API (read-only S3 reader credentials only)."""

    s3_endpoint_url: str
    s3_region: str
    s3_addressing_style: str
    s3_access_key: str = field(repr=False)
    s3_secret_key: str = field(repr=False)
    bearer_token: str = field(repr=False)
    telecom_bucket: str = "telecom-batches"
    vehicle_bucket: str = "vehicle-batches"
    s3_connect_timeout: int = 5
    s3_read_timeout: int = 60
    s3_max_pool_connections: int = 32
    stream_chunk_bytes: int = 65536
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        parsed = urlsplit(self.s3_endpoint_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Invalid S3_ENDPOINT_URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("S3_ENDPOINT_URL must not embed credentials, query strings, or fragments")
        if self.s3_addressing_style not in VALID_ADDRESSING_STYLES:
            raise ValueError("Invalid S3_ADDRESSING_STYLE")
        if self.telecom_bucket == self.vehicle_bucket:
            raise ValueError("S3_TELECOM_BUCKET and S3_VEHICLE_BUCKET must be distinct")
        if not self.bearer_token or len(self.bearer_token) < MIN_BEARER_TOKEN_LENGTH:
            raise ValueError(f"BATCH_API_BEARER_TOKEN must be at least {MIN_BEARER_TOKEN_LENGTH} characters long")
        if not is_valid_bearer_token_syntax(self.bearer_token):
            raise ValueError("BATCH_API_BEARER_TOKEN must contain only valid ASCII Bearer token characters")

    def __repr__(self) -> str:
        return (
            "BatchApiSettings("
            f"s3_region={self.s3_region!r}, "
            f"s3_addressing_style={self.s3_addressing_style!r}, "
            "s3_access_key='***', s3_secret_key='***', bearer_token='***', "
            f"telecom_bucket={self.telecom_bucket!r}, "
            f"vehicle_bucket={self.vehicle_bucket!r}, "
            f"s3_connect_timeout={self.s3_connect_timeout!r}, "
            f"s3_read_timeout={self.s3_read_timeout!r}, "
            f"s3_max_pool_connections={self.s3_max_pool_connections!r}, "
            f"stream_chunk_bytes={self.stream_chunk_bytes!r}, "
            f"log_level={self.log_level!r})"
        )

    def safe_summary(self) -> dict[str, Any]:
        return {
            "s3_region": self.s3_region,
            "s3_addressing_style": self.s3_addressing_style,
            "telecom_bucket": self.telecom_bucket,
            "vehicle_bucket": self.vehicle_bucket,
            "s3_connect_timeout": self.s3_connect_timeout,
            "s3_read_timeout": self.s3_read_timeout,
            "s3_max_pool_connections": self.s3_max_pool_connections,
            "stream_chunk_bytes": self.stream_chunk_bytes,
            "log_level": self.log_level,
        }

    def bucket_for(self, dataset: str) -> str:
        if dataset == "telecom":
            return self.telecom_bucket
        if dataset == "vehicle":
            return self.vehicle_bucket
        raise ValueError(f"Unsupported dataset: {dataset}")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> BatchApiSettings:
        env = os.environ if environ is None else environ
        return cls(
            s3_endpoint_url=_read_required_str(env, "S3_ENDPOINT_URL").rstrip("/"),
            s3_region=(env.get("S3_REGION") or "us-east-1").strip(),
            s3_addressing_style=(env.get("S3_ADDRESSING_STYLE") or "path").strip().lower(),
            s3_access_key=_read_required_str(env, "S3_READER_ACCESS_KEY", strip=False),
            s3_secret_key=_read_required_str(env, "S3_READER_SECRET_KEY", strip=False),
            bearer_token=_read_bearer_token(env, "BATCH_API_BEARER_TOKEN"),
            telecom_bucket=_read_bucket(env, "S3_TELECOM_BUCKET", "telecom-batches"),
            vehicle_bucket=_read_bucket(env, "S3_VEHICLE_BUCKET", "vehicle-batches"),
            s3_connect_timeout=_read_int(env, "S3_CONNECT_TIMEOUT", 5, min_value=1, max_value=60),
            s3_read_timeout=_read_int(env, "S3_READ_TIMEOUT", 60, min_value=1, max_value=600),
            s3_max_pool_connections=_read_int(env, "S3_MAX_POOL_CONNECTIONS", 32, min_value=1, max_value=256),
            stream_chunk_bytes=_read_int(
                env, "BATCH_STREAM_CHUNK_BYTES", 65536, min_value=4096, max_value=1024 * 1024
            ),
            log_level=_read_log_level(env, "LOG_LEVEL", "INFO"),
        )
