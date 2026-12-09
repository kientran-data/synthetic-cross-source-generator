"""Request validation and typed Pydantic response schemas for BHXH Query API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from typing import Any
import unicodedata

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from queries import MAX_POSTGRES_OFFSET

ALLOWED_QUERY_PARAMS = frozenset({"from_date", "to_date", "province", "page", "page_size"})
ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
STRICT_INT_RE = re.compile(r"^[+-]?[0-9]+$")
MAX_INT_DIGITS = 19
MAX_PROVINCE_LENGTH = 128
DEFAULT_PAGE = 1
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100


def _api_error(status_code: int, code: str, message: str) -> HTTPException:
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


def _parse_iso_date(raw: str, param_name: str) -> date:
    if not raw or not ISO_DATE_RE.fullmatch(raw):
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            f"{param_name} must use YYYY-MM-DD format",
        )
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            f"{param_name} is not a valid calendar date",
        ) from None


def _parse_province(raw: str) -> str:
    if _contains_control_chars(raw):
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            "province must not contain control characters",
        )
    trimmed = raw.strip()
    if not trimmed:
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            "province must not be empty",
        )
    if len(trimmed) > MAX_PROVINCE_LENGTH:
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            f"province must be at most {MAX_PROVINCE_LENGTH} characters",
        )
    return trimmed


def _parse_strict_int(raw: str, param_name: str, *, min_value: int, max_value: int | None = None) -> int:
    text = raw.strip()
    if not text or not STRICT_INT_RE.fullmatch(text):
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            f"{param_name} must be an integer",
        )
    digits = text.lstrip("+-")
    if len(digits) > MAX_INT_DIGITS:
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            f"{param_name} is out of supported integer range",
        )
    try:
        value = int(text)
    except (ValueError, OverflowError):
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            f"{param_name} is out of supported integer range",
        ) from None
    if value < min_value:
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            f"{param_name} must be >= {min_value}",
        )
    if max_value is not None and value > max_value:
        raise _api_error(
            422,
            "VALIDATION_ERROR",
            f"{param_name} must be <= {max_value}",
        )
    return value


@dataclass(frozen=True)
class BHXHQueryParams:
    """Validated filter and pagination parameters for GET /api/v1/bhxh."""

    from_date: date | None
    to_date: date | None
    province: str | None
    page: int
    page_size: int


def parse_bhxh_query_params(request: Request) -> BHXHQueryParams:
    """Strictly validate query parameters, rejecting unknown, duplicate, or invalid values."""
    seen: dict[str, str] = {}
    for key, value in request.query_params.multi_items():
        if key not in ALLOWED_QUERY_PARAMS:
            raise _api_error(422, "VALIDATION_ERROR", "Unknown query parameter")
        if key in seen:
            raise _api_error(422, "VALIDATION_ERROR", "Duplicate query parameter")
        seen[key] = value

    from_date = _parse_iso_date(seen["from_date"], "from_date") if "from_date" in seen else None
    to_date = _parse_iso_date(seen["to_date"], "to_date") if "to_date" in seen else None
    province = _parse_province(seen["province"]) if "province" in seen else None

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
        raise _api_error(422, "VALIDATION_ERROR", "Pagination offset out of range")

    if from_date is not None and to_date is not None and from_date > to_date:
        raise _api_error(
            422,
            "INVALID_DATE_RANGE",
            "from_date must be less than or equal to to_date",
        )

    if from_date is None and to_date is None and province is None:
        raise _api_error(
            400,
            "FILTER_REQUIRED",
            "At least one of from_date, to_date, or province is required",
        )

    return BHXHQueryParams(
        from_date=from_date,
        to_date=to_date,
        province=province,
        page=page,
        page_size=page_size,
    )


class ErrorDetail(BaseModel):
    """Sanitized machine-readable error payload."""

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Consistent error envelope returned by business API endpoints."""

    detail: ErrorDetail


class SocialInsuranceRecord(BaseModel):
    """Exact 26-field source record from public.social_insurance."""

    model_config = ConfigDict(extra="forbid")

    insurance_start_date: str = Field(
        ...,
        description="Insurance participation episode start date (YYYY-MM-DD).",
        json_schema_extra={"format": "date"},
    )
    medical_facility_code: str
    initial_care_facility: str
    insurance_agency_name: str
    full_name: str
    date_of_birth: str = Field(
        ...,
        description="Date of birth (YYYY-MM-DD).",
        json_schema_extra={"format": "date"},
    )
    gender: str
    insurance_number: str
    health_insurance_number: str
    ethnicity: str
    residence_commune: str
    residence_province: str
    residence_commune_old: str
    residence_district_old: str
    residence_province_old: str
    residence_commune_new: str
    residence_province_new: str
    residence_address_old: str
    residence_address_new: str
    identity_document_number: str
    identity_document_type: str
    nationality: str
    insurance_salary: str = Field(
        ...,
        description="Exact decimal salary string in VND with two decimal places.",
        pattern=r"^\d+\.\d{2}$",
    )
    occupation: str
    employer_name: str
    employer_tax_token: str

    @field_validator("insurance_start_date", "date_of_birth", mode="before")
    @classmethod
    def _serialize_date(cls, value: Any) -> str:
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, str) and ISO_DATE_RE.fullmatch(value):
            date.fromisoformat(value)
            return value
        raise ValueError("Expected ISO YYYY-MM-DD date value")

    @field_validator("insurance_salary", mode="before")
    @classmethod
    def _serialize_salary(cls, value: Any) -> str:
        if isinstance(value, float) or isinstance(value, bool):
            raise ValueError("Monetary values must not be binary floating point")
        if isinstance(value, Decimal):
            dec = value
        elif isinstance(value, (int, str)):
            try:
                dec = Decimal(str(value))
            except InvalidOperation as exc:
                raise ValueError("Invalid decimal salary value") from exc
        else:
            raise ValueError("Expected Decimal salary value")
        if not dec.is_finite():
            raise ValueError("Salary must be finite")
        return f"{dec.quantize(Decimal('0.01')):.2f}"


class BHXHQueryResponse(BaseModel):
    """Paginated response envelope for GET /api/v1/bhxh."""

    page: int = Field(..., ge=1)
    page_size: int = Field(..., ge=1, le=MAX_PAGE_SIZE)
    count: int = Field(..., ge=0)
    total_records: int = Field(..., ge=0)
    total_pages: int = Field(..., ge=0)
    has_next: bool
    data: list[SocialInsuranceRecord]
