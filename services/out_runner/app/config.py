"""Runtime configuration, token-env resolution, and sanitization for OUT Job Runner."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse
import uuid

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
ALLOWED_SCHEMES = frozenset({"http", "https"})


def generate_job_id(prefix: str = "job") -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    short = uuid.uuid4().hex[:8]
    return f"{prefix}_{ts}_{short}"


def validate_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ALLOWED_SCHEMES or not parsed.netloc:
        raise ValueError(f"Invalid URL (must be http/https with host): {url!r}")
    return url.strip()


def resolve_token_from_env(token_env: str | None) -> str | None:
    """Resolve bearer token strictly from environment variable name (never CLI literal)."""
    if not token_env:
        return None
    name = token_env.strip()
    if not ENV_NAME_RE.fullmatch(name):
        raise ValueError(f"Invalid environment variable name for --token-env: {name!r}")
    val = os.environ.get(name)
    if val is None or not val.strip():
        raise ValueError(f"Token environment variable '{name}' is not set or empty")
    return val.strip()


def parse_kv_params(param_items: list[str] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in param_items or []:
        if "=" not in item:
            raise ValueError(f"Parameter must be in KEY=VALUE format: {item!r}")
        k, v = item.split("=", 1)
        k = k.strip()
        if not k:
            raise ValueError(f"Empty parameter key in {item!r}")
        result[k] = v
    return result


def parse_bool_flag(raw: str | bool) -> bool:
    if isinstance(raw, bool):
        return raw
    low = str(raw).strip().lower()
    if low in {"true", "1", "yes", "on"}:
        return True
    if low in {"false", "0", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean value: {raw!r} (expected true/false)")


@dataclass(frozen=True)
class MongoSettings:
    enabled: bool = False
    uri: str = field(default="", repr=False)
    database: str = "out_sink"
    collection: str = "query_records"
    mode: str = "record"  # "record" or "response"
    batch_size: int = 500
    connect_timeout_ms: int = 5000
    server_selection_timeout_ms: int = 5000

    def sanitized_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "database": self.database if self.enabled else None,
            "collection": self.collection if self.enabled else None,
            "mode": self.mode if self.enabled else None,
            "batch_size": self.batch_size if self.enabled else None,
        }

    @classmethod
    def from_args(
        cls,
        *,
        save_data: bool,
        sink: str,
        mongo_uri_env: str = "MONGO_URI",
        mongo_db: str | None = None,
        mongo_collection: str | None = None,
        mongo_mode: str = "record",
        mongo_batch_size: int = 500,
    ) -> MongoSettings:
        if not save_data or sink != "mongo":
            return cls(enabled=False)
        if mongo_mode not in {"record", "response"}:
            raise ValueError("mongo_mode must be 'record' or 'response'")
        if mongo_batch_size < 1 or mongo_batch_size > 5000:
            raise ValueError("mongo_batch_size must be between 1 and 5000")
        uri = resolve_token_from_env(mongo_uri_env)
        if not uri:
            raise ValueError(f"MongoDB URI env var '{mongo_uri_env}' is required when --sink=mongo")
        db_name = (mongo_db or os.environ.get("MONGO_DB") or "out_sink").strip()
        coll_name = (mongo_collection or os.environ.get("MONGO_COLLECTION") or "query_records").strip()
        return cls(
            enabled=True,
            uri=uri,
            database=db_name,
            collection=coll_name,
            mode=mongo_mode,
            batch_size=mongo_batch_size,
        )


def resolve_output_dir(output_dir: str | None, job_id: str) -> Path:
    base = Path(output_dir or os.environ.get("OUT_REPORTS_DIR") or "/data/reports")
    target = base / job_id
    target.mkdir(parents=True, exist_ok=True)
    return target
