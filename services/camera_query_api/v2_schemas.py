"""Strict request validation and typed Pydantic response models for Camera Query API v2."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import math
import re
from typing import Any
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from v2_queries import MAX_POSTGRES_OFFSET

try:
    VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
except ZoneInfoNotFoundError:  # pragma: no cover - slim images without tzdata
    VN_TZ = timezone(timedelta(hours=7))

ALLOWED_V2_QUERY_PARAMS = frozenset(
    {
        "camera_id",
        "road_name",
        "observed_at_from",
        "observed_at_to",
        "page",
        "page_size",
    }
)

ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
ISO_DATETIME_TZ_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])$"
)
STRICT_INT_RE = re.compile(r"^[+-]?[0-9]+$")
MAX_INT_DIGITS = 19
MAX_TIMESTAMP_LENGTH = 64
MAX_CAMERA_ID_LENGTH = 128
MAX_ROAD_NAME_LENGTH = 256
DEFAULT_PAGE = 1
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100


def _v2_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
    )


def _contains_control_chars(value: str) -> bool:
    for ch in value:
        code = ord(ch)
        if code < 32 or code == 127 or unicodedata.category(ch).startswith("C"):
            return True
    return False


def _parse_text_filter(raw: str, param_name: str, max_length: int) -> str:
    if len(raw) > max_length * 4:
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} exceeds maximum length")
    if _contains_control_chars(raw):
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} must not contain control characters")
    trimmed = raw.strip()
    if not trimmed:
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} must not be empty")
    if len(trimmed) > max_length:
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} exceeds maximum length")
    return trimmed


def _parse_strict_int(raw: str, param_name: str, *, min_value: int, max_value: int | None = None) -> int:
    text = raw.strip()
    if not text or not STRICT_INT_RE.fullmatch(text):
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} must be an integer")
    digits = text.lstrip("+-")
    if len(digits) > MAX_INT_DIGITS:
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} is out of supported integer range")
    try:
        value = int(text)
    except (ValueError, OverflowError):
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} is out of supported integer range") from None
    if value < min_value:
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} must be <= {max_value}")
    return value


def parse_v2_time_bound(raw: str, param_name: str, *, is_upper: bool) -> tuple[datetime, bool]:
    """Parse YYYY-MM-DD (Vietnam local day) or TZ-aware ISO-8601 datetime into UTC.

    Returns (utc_datetime, is_exclusive_upper).
    """
    if len(raw) > MAX_TIMESTAMP_LENGTH:
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} exceeds maximum timestamp length")
    if _contains_control_chars(raw):
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} must not contain control characters")
    text = raw.strip()
    if not text:
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} must not be empty")

    # 1. Exact date-only YYYY-MM-DD interpreted in Asia/Ho_Chi_Minh
    if ISO_DATE_RE.fullmatch(text):
        try:
            d = date.fromisoformat(text)
            if is_upper:
                d = d + timedelta(days=1)
            local_dt = datetime.combine(d, time.min, tzinfo=VN_TZ)
            return local_dt.astimezone(timezone.utc), is_upper
        except (ValueError, OverflowError):
            raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} is not a valid calendar date") from None

    # 2. Explicit timezone-aware ISO-8601 datetime (offset or Z)
    if not ISO_DATETIME_TZ_RE.fullmatch(text):
        raise _v2_error(
            422,
            "VALIDATION_ERROR",
            f"{param_name} must be YYYY-MM-DD or timezone-aware ISO-8601 datetime",
        )

    iso_text = f"{text[:-1]}+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(iso_text)
    except (ValueError, OverflowError):
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} is not a valid datetime") from None

    offset = parsed.utcoffset()
    if offset is None or abs(offset) >= timedelta(hours=24):
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} must include a valid timezone offset")

    try:
        utc_dt = parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise _v2_error(422, "VALIDATION_ERROR", f"{param_name} is out of supported range") from None

    return utc_dt, False


def format_utc_iso_z(value: datetime) -> str:
    """Serialize a timezone-aware datetime as ISO-8601 UTC with Z suffix, preserving fractional seconds."""
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("Expected timezone-aware datetime")
    utc = value.astimezone(timezone.utc)
    if utc.microsecond:
        frac = f"{utc.microsecond:06d}".rstrip("0")
        return utc.strftime("%Y-%m-%dT%H:%M:%S") + f".{frac}Z"
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class CameraV2QueryParams:
    """Validated query filter and pagination parameters for GET /api/v2/camera/observations."""

    camera_id: str | None
    road_name: str | None
    observed_at_from: datetime | None
    observed_at_to: datetime | None
    observed_at_to_exclusive: bool
    page: int
    page_size: int


def parse_camera_v2_query_params(request: Request) -> CameraV2QueryParams:
    """Strictly validate all v2 query parameters, rejecting unknown or duplicate keys."""
    seen: dict[str, str] = {}
    for key, value in request.query_params.multi_items():
        if key not in ALLOWED_V2_QUERY_PARAMS:
            raise _v2_error(422, "VALIDATION_ERROR", "Unknown query parameter")
        if key in seen:
            raise _v2_error(422, "VALIDATION_ERROR", "Duplicate query parameter")
        seen[key] = value

    camera_id = (
        _parse_text_filter(seen["camera_id"], "camera_id", MAX_CAMERA_ID_LENGTH)
        if "camera_id" in seen
        else None
    )
    road_name = (
        _parse_text_filter(seen["road_name"], "road_name", MAX_ROAD_NAME_LENGTH)
        if "road_name" in seen
        else None
    )

    observed_at_from: datetime | None = None
    if "observed_at_from" in seen:
        observed_at_from, _ = parse_v2_time_bound(
            seen["observed_at_from"], "observed_at_from", is_upper=False
        )

    observed_at_to: datetime | None = None
    observed_at_to_exclusive = False
    if "observed_at_to" in seen:
        observed_at_to, observed_at_to_exclusive = parse_v2_time_bound(
            seen["observed_at_to"], "observed_at_to", is_upper=True
        )

    page = (
        _parse_strict_int(seen["page"], "page", min_value=1)
        if "page" in seen
        else DEFAULT_PAGE
    )
    page_size = (
        _parse_strict_int(seen["page_size"], "page_size", min_value=1, max_value=MAX_PAGE_SIZE)
        if "page_size" in seen
        else DEFAULT_PAGE_SIZE
    )

    if (page - 1) * page_size > MAX_POSTGRES_OFFSET:
        raise _v2_error(422, "VALIDATION_ERROR", "Pagination offset out of range")

    if observed_at_from is not None and observed_at_to is not None:
        if observed_at_to_exclusive:
            if observed_at_from >= observed_at_to:
                raise _v2_error(422, "INVALID_DATE_RANGE", "Invalid observation time range")
        else:
            if observed_at_from > observed_at_to:
                raise _v2_error(422, "INVALID_DATE_RANGE", "Invalid observation time range")

    if (
        camera_id is None
        and road_name is None
        and observed_at_from is None
        and observed_at_to is None
    ):
        raise _v2_error(
            400,
            "FILTER_REQUIRED",
            "At least one of camera_id, road_name, observed_at_from, or observed_at_to is required",
        )

    return CameraV2QueryParams(
        camera_id=camera_id,
        road_name=road_name,
        observed_at_from=observed_at_from,
        observed_at_to=observed_at_to,
        observed_at_to_exclusive=observed_at_to_exclusive,
        page=page,
        page_size=page_size,
    )


class CameraErrorDetail(BaseModel):
    """Sanitized machine-readable v2 error detail."""

    code: str
    message: str


class CameraErrorResponse(BaseModel):
    """Consistent v2 error envelope."""

    detail: CameraErrorDetail


class CameraObservationRecord(BaseModel):
    """Exact 21-field operational source record from public.camera_observations."""

    model_config = ConfigDict(extra="forbid")

    observation_id: str
    camera_id: str
    location_code: str
    camera_name: str
    road_name: str
    province_name: str
    latitude: float
    longitude: float
    observed_at: str = Field(
        ...,
        description="Observation event timestamp in ISO-8601 UTC (Z).",
        json_schema_extra={"format": "date-time"},
    )
    detected_plate_number: str
    detected_plate_color: str
    detected_vehicle_type: str
    confidence_score: float
    speed_kph: float
    lane_number: int
    image_snapshot_path: str
    observation_direction: str
    camera_location_address: str
    camera_managing_agency: str
    source_updated_at: str = Field(
        ...,
        description="Source update timestamp in ISO-8601 UTC (Z).",
        json_schema_extra={"format": "date-time"},
    )
    plate_crop_image_path: str

    @field_validator("observed_at", "source_updated_at", mode="before")
    @classmethod
    def _serialize_timestamp(cls, value: Any) -> str:
        if isinstance(value, datetime):
            return format_utc_iso_z(value)
        if isinstance(value, str) and ISO_DATETIME_TZ_RE.fullmatch(value):
            iso_text = f"{value[:-1]}+00:00" if value.endswith("Z") else value
            return format_utc_iso_z(datetime.fromisoformat(iso_text))
        raise ValueError("Expected timezone-aware timestamp")

    @field_validator("latitude", "longitude", "confidence_score", "speed_kph", mode="before")
    @classmethod
    def _validate_finite_float(cls, value: Any) -> float:
        if isinstance(value, bool):
            raise ValueError("Expected numeric measurement, not boolean")
        num = float(value)
        if not math.isfinite(num):
            raise ValueError("Measurement must be a finite number")
        return num

    @field_validator("lane_number", mode="before")
    @classmethod
    def _validate_lane_int(cls, value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("lane_number must be an integer")
        return value


class CameraQueryResponse(BaseModel):
    """Paginated response envelope for GET /api/v2/camera/observations."""

    page: int = Field(..., ge=1)
    page_size: int = Field(..., ge=1, le=MAX_PAGE_SIZE)
    count: int = Field(..., ge=0)
    total_records: int = Field(..., ge=0)
    total_pages: int = Field(..., ge=0)
    has_next: bool
    data: list[CameraObservationRecord]
