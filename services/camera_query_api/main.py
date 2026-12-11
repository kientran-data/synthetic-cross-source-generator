"""Camera observation lookup API (read-only).

Single-version backend service powering NODE Gateway camera queries:
- GET /live (liveness probe without DB queries)
- GET /api/v2/camera/health (readiness probe via pooled PostgreSQL connection)
- GET /api/v2/camera/observations (Bearer-authenticated filtered & paginated query)
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI

from v2_config import CameraV2Settings
from v2_database import CameraV2Database
from v2_routes import CameraV2DatabaseBackend, build_v2_router

LOGGER = logging.getLogger("camera_query_api")


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    LOGGER.setLevel(level)


def create_app(
    *,
    v2_settings: CameraV2Settings | None = None,
    v2_db: CameraV2DatabaseBackend | None = None,
) -> FastAPI:
    """Create the consolidated Camera Query API application."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.v2_settings = None
        application.state.v2_db = None

        try:
            cfg = v2_settings or CameraV2Settings.from_env()
        except ValueError as exc:
            LOGGER.error("Camera Query API configuration error: %s", exc)
            raise RuntimeError(f"Camera Query API startup failed: {exc}") from None

        _configure_logging(cfg.log_level)
        LOGGER.info("Starting Camera Query API with config=%s", cfg.safe_summary())

        database: CameraV2DatabaseBackend = v2_db if v2_db is not None else CameraV2Database(cfg)
        application.state.v2_settings = cfg
        application.state.v2_db = database

        try:
            await asyncio.to_thread(database.open)
            await asyncio.to_thread(database.check_connection)
        except Exception as exc:
            LOGGER.error(
                "Camera Query API startup failed during database initialization (%s)",
                type(exc).__name__,
            )
            try:
                await asyncio.to_thread(database.close)
            except Exception as close_exc:
                LOGGER.warning(
                    "Cleanup during startup failure encountered %s",
                    type(close_exc).__name__,
                )
            raise RuntimeError(
                "Camera Query API startup failed during database initialization"
            ) from None

        LOGGER.info("Camera Query API startup complete")
        try:
            yield
        finally:
            try:
                await asyncio.to_thread(database.close)
            except Exception as close_exc:
                LOGGER.warning(
                    "Error while closing database pool during shutdown (%s)",
                    type(close_exc).__name__,
                )
            LOGGER.info("Camera Query API shutdown complete")

    application = FastAPI(title="Camera Query API", version="2.0.0", lifespan=lifespan)

    @application.get("/live")
    async def live() -> dict[str, str]:
        """Liveness probe; intentionally does not query PostgreSQL."""
        return {
            "status": "ok",
            "service": "camera-query-api",
        }

    application.include_router(build_v2_router())

    return application


app = create_app()
