"""Route parameter allowlists, request-ID sanitization, and response envelope validation."""

from __future__ import annotations

import re
from typing import Any
import unicodedata
import uuid

from fastapi import HTTPException, Request
from pydantic import BaseModel

ALLOWED_BHXH_PARAMS = frozenset({"from_date", "to_date", "province", "page", "page_size"})
ALLOWED_CAMERA_PARAMS = frozenset(
    {"camera_id", "road_name", "observed_at_from", "observed_at_to", "page", "page_size"}
)
ALLOWED_BATCH_LIST_PARAMS = frozenset({"page_size", "continuation_token"})
ALLOWED_BATCH_DATASETS = frozenset({"telecom", "vehicle"})
SAFE_BATCH_FILENAMES = frozenset({"src_telecom_customers.csv", "src_vehicle_registrations.csv"})

CREDENTIAL_PARAM_NAMES = frozenset(
    {
        "token",
        "access_token",
        "api_key",
        "apikey",
        "key",
        "auth",
        "authorization",
        "bearer",
        "password",
        "secret",
    }
)

EXPECTED_PAGINATED_KEYS = frozenset(
    {"page", "page_size", "count", "total_records", "total_pages", "has_next", "data"}
)
EXPECTED_BATCH_LIST_KEYS = frozenset({"dataset", "count", "has_next", "next_token", "data"})
EXPECTED_BATCH_SUMMARY_KEYS = frozenset(
    {"batch_id", "filename", "format", "size_bytes", "row_count", "column_count", "sha256", "created_at"}
)
EXPECTED_BATCH_MANIFEST_KEYS = frozenset(
    {
        "schema_version",
        "batch_id",
        "dataset",
        "filename",
        "format",
        "content_type",
        "size_bytes",
        "row_count",
        "column_count",
        "sha256",
        "created_at",
    }
)

ALLOWED_BACKEND_ERROR_STATUS_CODES: dict[int, frozenset[str]] = {
    400: frozenset({"FILTER_REQUIRED"}),
    404: frozenset({"BATCH_NOT_FOUND"}),
    422: frozenset({"VALIDATION_ERROR", "INVALID_DATE_RANGE"}),
    503: frozenset(
        {
            "DATABASE_UNAVAILABLE",
            "DATABASE_BUSY",
            "QUERY_TIMEOUT",
            "STORAGE_UNAVAILABLE",
            "STORAGE_TIMEOUT",
            "BATCH_METADATA_INCONSISTENT",
        }
    ),
}

FORBIDDEN_GROUND_TRUTH_KEYS = frozenset(
    {
        "person_id",
        "vehicle_id",
        "registered_owner_person_id",
        "trip_id",
        "insurance_record_id",
        "source_row_index",
    }
)

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SAFE_DISPOSITION_RE = re.compile(r'^attachment;\s*filename="(src_[a-z_]+\.csv)"$')

MAX_RAW_PARAM_VALUE_LENGTH = 2048
MAX_ERROR_MESSAGE_LENGTH = 256


class GatewayErrorDetail(BaseModel):
    """Sanitized machine-readable Gateway error detail."""

    code: str
    message: str


class GatewayErrorResponse(BaseModel):
    """Standardized error envelope shared by Gateway and internal backends."""

    detail: GatewayErrorDetail


def gateway_error_body(code: str, message: str) -> dict[str, dict[str, str]]:
    """Build a sanitized Gateway error JSON payload."""
    return {"detail": {"code": code, "message": message}}


def _contains_control_chars(value: str) -> bool:
    for ch in value:
        code = ord(ch)
        if code < 32 or code == 127 or unicodedata.category(ch).startswith("C"):
            return True
    return False


def resolve_request_id(raw: str | None) -> str:
    """Validate optional client X-Request-ID or generate a safe UUIDv4 hex identifier."""
    if raw is not None:
        candidate = raw.strip()
        if REQUEST_ID_RE.fullmatch(candidate):
            return candidate
    return uuid.uuid4().hex


def validate_batch_dataset(dataset: str) -> str:
    if dataset not in ALLOWED_BATCH_DATASETS:
        raise HTTPException(
            status_code=422,
            detail={"code": "VALIDATION_ERROR", "message": "Unsupported dataset; expected telecom or vehicle"},
        )
    return dataset


def validate_batch_id(batch_id: str) -> str:
    if not UUID_RE.fullmatch(batch_id):
        raise HTTPException(
            status_code=422,
            detail={"code": "VALIDATION_ERROR", "message": "batch_id must be a valid lowercase UUID"},
        )
    return batch_id


def extract_validated_query_params(
    request: Request,
    allowed_params: frozenset[str],
) -> list[tuple[str, str]]:
    """Validate raw query parameter allowlist, uniqueness, and structural safety."""
    seen: set[str] = set()
    validated: list[tuple[str, str]] = []

    for key, value in request.query_params.multi_items():
        if key.lower() in CREDENTIAL_PARAM_NAMES:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "VALIDATION_ERROR",
                    "message": "Credentials must not be passed in query parameters",
                },
            )
        if key not in allowed_params:
            raise HTTPException(
                status_code=422,
                detail={"code": "VALIDATION_ERROR", "message": "Unknown query parameter"},
            )
        if key in seen:
            raise HTTPException(
                status_code=422,
                detail={"code": "VALIDATION_ERROR", "message": "Duplicate query parameter"},
            )
        if len(value) > MAX_RAW_PARAM_VALUE_LENGTH:
            raise HTTPException(
                status_code=422,
                detail={"code": "VALIDATION_ERROR", "message": "Query parameter exceeds maximum length"},
            )
        if _contains_control_chars(value):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "VALIDATION_ERROR",
                    "message": "Query parameter must not contain control characters",
                },
            )
        seen.add(key)
        validated.append((key, value))

    return validated


def validate_paginated_response(payload: Any) -> dict[str, Any] | None:
    """Verify upstream HTTP 200 query payload conforms to the standardized 7-field contract."""
    if not isinstance(payload, dict) or set(payload.keys()) != EXPECTED_PAGINATED_KEYS:
        return None
    if (
        type(payload["page"]) is not int
        or type(payload["page_size"]) is not int
        or type(payload["count"]) is not int
        or type(payload["total_records"]) is not int
        or type(payload["total_pages"]) is not int
        or type(payload["has_next"]) is not bool
        or not isinstance(payload["data"], list)
    ):
        return None
    if payload["count"] != len(payload["data"]):
        return None

    for item in payload["data"]:
        if not isinstance(item, dict) or not FORBIDDEN_GROUND_TRUTH_KEYS.isdisjoint(item.keys()):
            return None

    return payload


def validate_batch_list_response(payload: Any, expected_dataset: str) -> dict[str, Any] | None:
    """Verify upstream batch listing payload conforms to the public cursor-pagination contract."""
    if not isinstance(payload, dict) or set(payload.keys()) != EXPECTED_BATCH_LIST_KEYS:
        return None
    if (
        payload["dataset"] != expected_dataset
        or type(payload["count"]) is not int
        or type(payload["has_next"]) is not bool
        or (payload["next_token"] is not None and not isinstance(payload["next_token"], str))
        or not isinstance(payload["data"], list)
    ):
        return None
    if payload["count"] != len(payload["data"]):
        return None
    for item in payload["data"]:
        if not isinstance(item, dict) or set(item.keys()) != EXPECTED_BATCH_SUMMARY_KEYS:
            return None
        if not isinstance(item["sha256"], str) or not SHA256_RE.fullmatch(item["sha256"]):
            return None
    return payload


def validate_batch_manifest_response(
    payload: Any,
    expected_dataset: str,
    expected_batch_id: str,
) -> dict[str, Any] | None:
    """Verify upstream batch metadata manifest contains only safe approved fields."""
    if not isinstance(payload, dict) or set(payload.keys()) != EXPECTED_BATCH_MANIFEST_KEYS:
        return None
    if (
        payload["dataset"] != expected_dataset
        or payload["batch_id"] != expected_batch_id
        or payload["filename"] not in SAFE_BATCH_FILENAMES
        or not isinstance(payload["sha256"], str)
        or not SHA256_RE.fullmatch(payload["sha256"])
        or type(payload["size_bytes"]) is not int
        or payload["size_bytes"] < 1
    ):
        return None
    return payload


def validate_download_headers(headers: Any) -> dict[str, str] | None:
    """Extract and validate safe CSV download headers from Batch API before streaming."""
    content_type = str(headers.get("content-type", "")).lower()
    if not content_type.startswith("text/csv"):
        return None

    sha256 = str(headers.get("x-content-sha256", "")).strip()
    if not SHA256_RE.fullmatch(sha256):
        return None

    disposition = str(headers.get("content-disposition", "")).strip()
    match = SAFE_DISPOSITION_RE.fullmatch(disposition)
    if not match or match.group(1) not in SAFE_BATCH_FILENAMES:
        return None

    safe_headers = {
        "Content-Disposition": f'attachment; filename="{match.group(1)}"',
        "X-Content-SHA256": sha256,
        "Cache-Control": "no-store",
        "Content-Encoding": "identity",
    }

    content_length = headers.get("content-length")
    if content_length is not None:
        raw_cl = str(content_length).strip()
        if not raw_cl.isdigit() or int(raw_cl) < 1:
            return None
        safe_headers["Content-Length"] = raw_cl

    return safe_headers


def validate_backend_error_response(status_code: int, payload: Any) -> tuple[str, str] | None:
    """Validate and extract an approved sanitized backend error (code, message) pair."""
    allowed_codes = ALLOWED_BACKEND_ERROR_STATUS_CODES.get(status_code)
    if not allowed_codes or not isinstance(payload, dict):
        return None
    detail = payload.get("detail")
    if not isinstance(detail, dict):
        return None
    code = detail.get("code")
    message = detail.get("message")
    if (
        not isinstance(code, str)
        or code not in allowed_codes
        or not isinstance(message, str)
        or not message.strip()
        or len(message) > MAX_ERROR_MESSAGE_LENGTH
        or _contains_control_chars(message)
    ):
        return None
    return code, message.strip()
