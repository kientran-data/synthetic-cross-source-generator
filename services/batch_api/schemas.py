"""Strict request validation, dataset-scoped cursor tokens, and manifest schemas for Batch API."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import re
import unicodedata

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

ALLOWED_DATASETS = frozenset({"telecom", "vehicle"})
EXPECTED_FILENAMES: dict[str, str] = {
    "telecom": "src_telecom_customers.csv",
    "vehicle": "src_vehicle_registrations.csv",
}
EXPECTED_COLUMN_COUNTS: dict[str, int] = {
    "telecom": 32,
    "vehicle": 28,
}

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
UTC_ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z$")
STRICT_INT_RE = re.compile(r"^[+-]?[0-9]+$")
ALLOWED_LIST_PARAMS = frozenset({"page_size", "continuation_token"})

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100
MAX_TOKEN_LENGTH = 2048


def batch_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _contains_control_chars(value: str) -> bool:
    for ch in value:
        code = ord(ch)
        if code < 32 or code == 127 or unicodedata.category(ch).startswith("C"):
            return True
    return False


def validate_dataset(dataset: str) -> str:
    if dataset not in ALLOWED_DATASETS:
        raise batch_error(422, "VALIDATION_ERROR", "Unsupported dataset; expected telecom or vehicle")
    return dataset


def validate_batch_id(batch_id: str) -> str:
    if not UUID_RE.fullmatch(batch_id):
        raise batch_error(422, "VALIDATION_ERROR", "batch_id must be a valid lowercase UUID")
    return batch_id


def encode_continuation_token(dataset: str, s3_token: str) -> str:
    """Wrap raw S3 continuation token with dataset binding so cursors cannot cross buckets."""
    raw = json.dumps({"v": 1, "d": dataset, "t": s3_token}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_continuation_token(dataset: str, opaque_token: str) -> str:
    """Decode and verify a dataset-scoped cursor token, rejecting tampered or cross-dataset tokens."""
    if not opaque_token or len(opaque_token) > MAX_TOKEN_LENGTH or _contains_control_chars(opaque_token):
        raise batch_error(422, "VALIDATION_ERROR", "Invalid continuation_token")
    if not opaque_token.isascii():
        raise batch_error(422, "VALIDATION_ERROR", "Invalid continuation_token")
    try:
        decoded = base64.urlsafe_b64decode(opaque_token.encode("ascii"))
        obj = json.loads(decoded.decode("utf-8"))
    except Exception:
        raise batch_error(422, "VALIDATION_ERROR", "Invalid continuation_token") from None

    if (
        not isinstance(obj, dict)
        or obj.get("v") != 1
        or obj.get("d") != dataset
        or not isinstance(obj.get("t"), str)
        or not obj["t"]
    ):
        raise batch_error(422, "VALIDATION_ERROR", "Invalid or mismatched continuation_token")
    return obj["t"]


@dataclass(frozen=True)
class BatchListParams:
    page_size: int
    s3_continuation_token: str | None


def parse_batch_list_params(request: Request, dataset: str) -> BatchListParams:
    """Strictly validate page_size and continuation_token without allowing unknown/duplicate keys."""
    seen: dict[str, str] = {}
    for key, value in request.query_params.multi_items():
        if key not in ALLOWED_LIST_PARAMS:
            raise batch_error(422, "VALIDATION_ERROR", "Unknown query parameter")
        if key in seen:
            raise batch_error(422, "VALIDATION_ERROR", "Duplicate query parameter")
        seen[key] = value

    page_size = DEFAULT_PAGE_SIZE
    if "page_size" in seen:
        raw_ps = seen["page_size"].strip()
        if not raw_ps or not STRICT_INT_RE.fullmatch(raw_ps) or len(raw_ps.lstrip("+-")) > 6:
            raise batch_error(422, "VALIDATION_ERROR", "page_size must be an integer")
        page_size = int(raw_ps)
        if page_size < 1 or page_size > MAX_PAGE_SIZE:
            raise batch_error(422, "VALIDATION_ERROR", f"page_size must be between 1 and {MAX_PAGE_SIZE}")

    s3_token: str | None = None
    if "continuation_token" in seen:
        s3_token = decode_continuation_token(dataset, seen["continuation_token"])

    return BatchListParams(page_size=page_size, s3_continuation_token=s3_token)


def reject_any_query_params(request: Request) -> None:
    if request.query_params.multi_items():
        raise batch_error(422, "VALIDATION_ERROR", "Unexpected query parameters")


class BatchErrorDetail(BaseModel):
    code: str
    message: str


class BatchErrorResponse(BaseModel):
    detail: BatchErrorDetail


class BatchManifest(BaseModel):
    """Published batch metadata manifest (never exposes internal URLs, keys, or credentials)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(..., ge=1, le=1)
    batch_id: str = Field(..., pattern=UUID_RE.pattern)
    dataset: str
    filename: str
    format: str = Field(..., pattern=r"^csv$")
    content_type: str = Field(..., pattern=r"^text/csv$")
    size_bytes: int = Field(..., ge=1)
    row_count: int = Field(..., ge=0)
    column_count: int = Field(..., ge=1)
    sha256: str = Field(..., pattern=SHA256_RE.pattern)
    created_at: str = Field(..., pattern=UTC_ISO_RE.pattern)


class BatchSummary(BaseModel):
    """Public batch listing item."""

    model_config = ConfigDict(extra="forbid")

    batch_id: str
    filename: str
    format: str
    size_bytes: int
    row_count: int
    column_count: int
    sha256: str
    created_at: str


class BatchListResponse(BaseModel):
    """Cursor-paginated batch listing response."""

    dataset: str
    count: int = Field(..., ge=0)
    has_next: bool
    next_token: str | None
    data: list[BatchSummary]


def validate_manifest_for_dataset(
    raw_manifest: object,
    *,
    expected_dataset: str,
    expected_batch_id: str | None = None,
) -> BatchManifest:
    """Validate manifest schema, dataset binding, expected filename, and column count."""
    manifest = BatchManifest.model_validate(raw_manifest)
    if manifest.dataset != expected_dataset:
        raise ValueError("Manifest dataset mismatch")
    if expected_batch_id is not None and manifest.batch_id != expected_batch_id:
        raise ValueError("Manifest batch_id mismatch")
    if manifest.filename != EXPECTED_FILENAMES[expected_dataset]:
        raise ValueError("Manifest filename does not match approved dataset contract")
    if manifest.column_count != EXPECTED_COLUMN_COUNTS[expected_dataset]:
        raise ValueError("Manifest column_count does not match approved dataset contract")
    return manifest
