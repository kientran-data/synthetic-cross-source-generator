"""Environment configuration for the operator-controlled batch uploader."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit

BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
VALID_ADDRESSING_STYLES = frozenset({"path", "virtual", "auto"})


def _read_required(environ: Mapping[str, str], name: str, *, strip: bool = True) -> str:
    raw = environ.get(name)
    if raw is None:
        raise ValueError(f"Missing required environment variable: {name}")
    val = raw.strip() if strip else raw
    if not val or not val.strip():
        raise ValueError(f"Environment variable must not be empty: {name}")
    return val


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
    val = default if raw is None or not raw.strip() else int(raw.strip())
    if val < min_value or (max_value is not None and val > max_value):
        raise ValueError(f"{name} out of supported range")
    return val


@dataclass(frozen=True)
class UploaderSettings:
    """Validated S3 uploader settings using restricted writer credentials only."""

    s3_endpoint_url: str
    s3_region: str
    s3_addressing_style: str
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)
    telecom_bucket: str
    vehicle_bucket: str
    sources_dir: Path
    connect_timeout: int = 5
    read_timeout: int = 60
    multipart_chunk_bytes: int = 8 * 1024 * 1024

    def __post_init__(self) -> None:
        parsed = urlsplit(self.s3_endpoint_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Invalid S3_ENDPOINT_URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("S3_ENDPOINT_URL must not embed credentials or query parameters")
        if self.s3_addressing_style not in VALID_ADDRESSING_STYLES:
            raise ValueError("Invalid S3_ADDRESSING_STYLE")
        if self.telecom_bucket == self.vehicle_bucket:
            raise ValueError("S3_TELECOM_BUCKET and S3_VEHICLE_BUCKET must be distinct")

    def __repr__(self) -> str:
        return (
            "UploaderSettings("
            f"s3_region={self.s3_region!r}, "
            f"s3_addressing_style={self.s3_addressing_style!r}, "
            "access_key='***', secret_key='***', "
            f"telecom_bucket={self.telecom_bucket!r}, "
            f"vehicle_bucket={self.vehicle_bucket!r}, "
            f"sources_dir={str(self.sources_dir)!r})"
        )

    def bucket_for(self, dataset: str) -> str:
        if dataset == "telecom":
            return self.telecom_bucket
        if dataset == "vehicle":
            return self.vehicle_bucket
        raise ValueError(f"Unsupported dataset: {dataset}")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> UploaderSettings:
        env = os.environ if environ is None else environ
        default_dir = Path("/data/sources") if Path("/data/sources").is_dir() else Path("output/sources")
        raw_dir = (env.get("BATCH_SOURCES_DIR") or "").strip()
        sources_dir = Path(raw_dir) if raw_dir else default_dir
        return cls(
            s3_endpoint_url=_read_required(env, "S3_ENDPOINT_URL").rstrip("/"),
            s3_region=(env.get("S3_REGION") or "us-east-1").strip(),
            s3_addressing_style=(env.get("S3_ADDRESSING_STYLE") or "path").strip().lower(),
            access_key=_read_required(env, "S3_UPLOADER_ACCESS_KEY", strip=False),
            secret_key=_read_required(env, "S3_UPLOADER_SECRET_KEY", strip=False),
            telecom_bucket=_read_bucket(env, "S3_TELECOM_BUCKET", "telecom-batches"),
            vehicle_bucket=_read_bucket(env, "S3_VEHICLE_BUCKET", "vehicle-batches"),
            sources_dir=sources_dir,
            connect_timeout=_read_int(env, "S3_CONNECT_TIMEOUT", 5, min_value=1, max_value=60),
            read_timeout=_read_int(env, "S3_READ_TIMEOUT", 60, min_value=1, max_value=600),
            multipart_chunk_bytes=_read_int(
                env,
                "S3_MULTIPART_CHUNK_BYTES",
                8 * 1024 * 1024,
                min_value=5 * 1024 * 1024,
                max_value=64 * 1024 * 1024,
            ),
        )
