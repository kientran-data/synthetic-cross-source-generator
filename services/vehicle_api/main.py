
from datetime import date, datetime, time, timedelta, timezone
import os
import hmac
import re

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv
from fastapi import FastAPI, Query, HTTPException, Depends, Header

load_dotenv()

app = FastAPI(
    title="Vehicle Registration API",
    version="1.1.0"
)

VN_TZ = timezone(timedelta(hours=7))
DATETIME_FORMAT = "%d-%m-%Y %H:%M:%S"

VEHICLE_API_KEY = os.getenv("VEHICLE_API_KEY", "")

if len(VEHICLE_API_KEY) < 16:
    raise RuntimeError(
        "VEHICLE_API_KEY must be configured with at least 16 characters"
    )


# ============================================================
# 1. API KEY AUTHENTICATION
# ============================================================

def verify_api_key(
    x_api_key: str | None = Header(
        default=None,
        alias="X-API-Key"
    )
):
    if not x_api_key or not hmac.compare_digest(
        x_api_key,
        VEHICLE_API_KEY
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key"
        )


# ============================================================
# 2. POSTGRESQL CONNECTION
# ============================================================

def get_connection():
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "synthetic_db"),
        user=os.getenv("POSTGRES_USER", "synthetic_user"),
        password=os.environ["POSTGRES_PASSWORD"],
        row_factory=dict_row,
        connect_timeout=5,
        options="-c timezone=Asia/Ho_Chi_Minh",
    )


# ============================================================
# 3. NORMALIZE PLATE NUMBER
# ============================================================

def normalize_plate(plate: str) -> str:
    normalized = re.sub(
        r"[^A-Z0-9]",
        "",
        plate.strip().upper()
    )

    if not normalized:
        raise HTTPException(
            status_code=422,
            detail="Invalid plate number"
        )

    return normalized


# ============================================================
# 4. FORMAT DATETIME TO VIETNAM TIME
# ============================================================

def format_datetime_vn(value):
    if value is None:
        return None

    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError(
                "Database datetime has no timezone"
            )

        return value.astimezone(VN_TZ).strftime(
            DATETIME_FORMAT
        )

    return value


# ============================================================
# 5. PARSE DATE FILTER
# ============================================================

def parse_date_filter(
    value: str | None,
    is_end: bool = False
):
    if value is None:
        return None

    value = value.strip()

    # DATE: YYYY-MM-DD
    try:
        parsed_date = date.fromisoformat(value)

        if is_end:
            parsed_date += timedelta(days=1)

        return datetime.combine(
            parsed_date,
            time.min,
            tzinfo=VN_TZ
        )

    except ValueError:
        pass

    # ISO 8601 DATETIME with timezone
    try:
        parsed_datetime = datetime.fromisoformat(value)

        if parsed_datetime.utcoffset() is None:
            raise ValueError(
                "Datetime must include timezone"
            )

        return parsed_datetime

    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=(
                "Invalid date format. Use YYYY-MM-DD "
                "or ISO 8601 datetime with timezone."
            )
        )


# ============================================================
# 6. HEALTH CHECK
# ============================================================

@app.get("/health")
def health():
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()

        return {
            "status": "ok",
            "database": "connected"
        }

    except psycopg.OperationalError:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )


# ============================================================
# 7. VEHICLE LOOKUP API
# ============================================================

@app.get(
    "/api/v1/vehicles",
    dependencies=[Depends(verify_api_key)]
)
def search_vehicles(
    plate_number: str | None = None,
    cccd: str | None = None,
    created_at_from: str | None = None,
    created_at_to: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    conditions = []
    params = []

    # Filter by plate number
    if plate_number:
        conditions.append("plate_number = %s")
        params.append(normalize_plate(plate_number))

    # Filter by CCCD
    if cccd:
        cccd = cccd.strip()

        if not re.fullmatch(r"\d{12}", cccd):
            raise HTTPException(
                status_code=422,
                detail="CCCD must contain exactly 12 digits"
            )

        conditions.append("owner_document_number = %s")
        params.append(cccd)

    # Filter by created_at
    date_from = parse_date_filter(created_at_from)
    date_to = parse_date_filter(
        created_at_to,
        is_end=True
    )

    if date_from and date_to and date_from >= date_to:
        raise HTTPException(
            status_code=422,
            detail="Invalid date range"
        )

    if date_from:
        conditions.append("created_at >= %s")
        params.append(date_from)

    if date_to:
        conditions.append("created_at < %s")
        params.append(date_to)

    # Require at least one filter
    if not conditions:
        raise HTTPException(
            status_code=400,
            detail="At least one filter is required"
        )

    # Parameterized SQL query
    query = """
        SELECT *
        FROM public.vehicle_registrations
        WHERE """ + " AND ".join(conditions) + """
        ORDER BY created_at DESC, plate_number ASC
        LIMIT %s OFFSET %s
    """

    params.extend([limit, offset])

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, params)
                rows = cur.fetchall()

    except psycopg.OperationalError:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )

    # Format timestamps for API response only
    for row in rows:
        row["created_at"] = format_datetime_vn(
            row["created_at"]
        )

        row["source_updated_at"] = format_datetime_vn(
            row["source_updated_at"]
        )

    return {
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "data": rows
    }
