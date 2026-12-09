"""Camera observation lookup API (read-only).

Preserves legacy v1 (/health, /api/v1/camera/observations), exposes standardized
liveness (/live), and optionally enables v2 (/api/v2/camera/health,
/api/v2/camera/observations) behind CAMERA_QUERY_V2_ENABLED.
"""
import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
import hmac
import logging
import os
import re

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query

from v2_config import CameraV2Settings, is_v2_enabled
from v2_database import CameraV2Database
from v2_routes import CameraV2DatabaseBackend, build_v2_router

load_dotenv()

LOGGER = logging.getLogger("camera_query_api")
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


def _configure_v2_logging(level_name: str) -> None:
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    LOGGER.setLevel(level)


def create_app(
    *,
    v2_enabled: bool | None = None,
    v2_settings: CameraV2Settings | None = None,
    v2_db: CameraV2DatabaseBackend | None = None,
) -> FastAPI:
    """Create the Camera Query API app with legacy v1 and optional feature-flagged v2."""
    try:
        enabled = is_v2_enabled() if v2_enabled is None else v2_enabled
    except ValueError as exc:
        raise RuntimeError(f"Camera Query API startup failed: {exc}") from None

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.v2_enabled = enabled
        application.state.v2_settings = None
        application.state.v2_db = None

        if not enabled:
            yield
            return

        try:
            cfg = v2_settings or CameraV2Settings.from_env()
        except ValueError as exc:
            LOGGER.error("Camera Query API v2 configuration error: %s", exc)
            raise RuntimeError(f"Camera Query API v2 startup failed: {exc}") from None

        _configure_v2_logging(cfg.log_level)
        LOGGER.info("Starting Camera Query API v2 with config=%s", cfg.safe_summary())

        database: CameraV2DatabaseBackend = v2_db if v2_db is not None else CameraV2Database(cfg)
        application.state.v2_settings = cfg
        application.state.v2_db = database

        try:
            await asyncio.to_thread(database.open)
            await asyncio.to_thread(database.check_connection)
        except Exception as exc:
            LOGGER.error(
                "Camera Query API v2 startup failed during database initialization (%s)",
                type(exc).__name__,
            )
            try:
                await asyncio.to_thread(database.close)
            except Exception as close_exc:
                LOGGER.warning(
                    "Cleanup during v2 startup failure encountered %s",
                    type(close_exc).__name__,
                )
            raise RuntimeError(
                "Camera Query API v2 startup failed during database initialization"
            ) from None

        LOGGER.info("Camera Query API v2 startup complete")
        try:
            yield
        finally:
            try:
                await asyncio.to_thread(database.close)
            except Exception as close_exc:
                LOGGER.warning(
                    "Error while closing v2 database pool during shutdown (%s)",
                    type(close_exc).__name__,
                )
            LOGGER.info("Camera Query API v2 shutdown complete")

    application = FastAPI(title="Camera Query API", version="1.0.0", lifespan=lifespan)

    @application.get("/live")
    async def live() -> dict[str, str]:
        """Liveness probe; intentionally does not query PostgreSQL."""
        return {
            "status": "ok",
            "service": "camera-query-api",
        }

    @application.get("/health")
    def health():
        try:
            with get_connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
            return {"status": "ok", "database": "connected"}
        except psycopg.OperationalError:
            raise HTTPException(status_code=503, detail="Database unavailable") from None

    @application.get("/api/v1/camera/observations", dependencies=[Depends(verify_api_key)])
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

    if enabled:
        application.include_router(build_v2_router())

    return application


app = create_app()
