"""Camera observation lookup API (read-only). Filter timestamps use observed_at."""
from datetime import date, datetime, time, timedelta, timezone
import hmac
import os
import re

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query

load_dotenv()

app = FastAPI(title="Camera Query API", version="1.0.0")
VN_TZ = timezone(timedelta(hours=7))
DATETIME_FORMAT = "%d-%m-%Y %H:%M:%S"
CAMERA_QUERY_API_KEY = os.getenv("CAMERA_QUERY_API_KEY", "")
if len(CAMERA_QUERY_API_KEY) < 16:
    raise RuntimeError("CAMERA_QUERY_API_KEY must have at least 16 characters")


def verify_api_key(x_api_key: str | None = Header(None, alias="X-API-Key")):
    if not x_api_key or not hmac.compare_digest(x_api_key, CAMERA_QUERY_API_KEY):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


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


def parse_time_filter(value: str | None, *, end: bool = False):
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise HTTPException(status_code=422, detail="Time filter cannot be blank")
    # Date-only ends are inclusive: '2026-10-26' covers that entire VN day.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            d = date.fromisoformat(value)
            if end:
                d += timedelta(days=1)
            return datetime.combine(d, time.min, tzinfo=VN_TZ)
        except (ValueError, OverflowError):
            raise HTTPException(status_code=422, detail="Invalid date filter") from None
    try:
        dt = datetime.fromisoformat(value)
        if dt.utcoffset() is None:
            raise ValueError("timezone required")
        return dt
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail="Use YYYY-MM-DD or ISO 8601 datetime with timezone (e.g. 2026-10-26T06:00:00+07:00)",
        ) from None


def format_datetime_vn(value):
    if value is None:
        return None
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("Expected timezone-aware PostgreSQL timestamp")
    return value.astimezone(VN_TZ).strftime(DATETIME_FORMAT)


@app.get("/health")
def health():
    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return {"status": "ok", "database": "connected"}
    except psycopg.OperationalError:
        raise HTTPException(status_code=503, detail="Database unavailable") from None


@app.get("/api/v1/camera/observations", dependencies=[Depends(verify_api_key)])
def search_observations(
    camera_id: str = Query(..., min_length=1, max_length=128),
    observed_at_from: str | None = None,
    observed_at_to: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    camera_id = camera_id.strip()
    if not camera_id:
        raise HTTPException(status_code=422, detail="camera_id cannot be blank")
    dt_from = parse_time_filter(observed_at_from)
    dt_to = parse_time_filter(observed_at_to, end=True)
    if dt_from and dt_to and dt_from >= dt_to:
        raise HTTPException(status_code=422, detail="Invalid time range")

    conditions = ["camera_id = %s"]
    params = [camera_id]
    if dt_from is not None:
        conditions.append("observed_at >= %s")
        params.append(dt_from)
    if dt_to is not None:
        conditions.append("observed_at < %s")
        params.append(dt_to)

    # All values are bound parameters; only static SQL fragments are joined.
    query = (
        "SELECT * FROM public.camera_observations WHERE "
        + " AND ".join(conditions)
        + " ORDER BY observed_at DESC, observation_id ASC LIMIT %s OFFSET %s"
    )
    params.extend((limit, offset))
    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
    except psycopg.OperationalError:
        raise HTTPException(status_code=503, detail="Database unavailable") from None

    for row in rows:
        row["observed_at"] = format_datetime_vn(row["observed_at"])
        row["source_updated_at"] = format_datetime_vn(row["source_updated_at"])

    return {"count": len(rows), "limit": limit, "offset": offset, "data": rows}
