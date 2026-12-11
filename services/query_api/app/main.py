"""FastAPI application factory for Generic Config-Driven Query API (single IN image)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
import logging
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.auth import verify_bearer_token
from app.batch_mode import build_batch_router, create_s3_client
from app.config_loader import RuntimeSettings, SourceConfig
from app.database import QueryDatabase, classify_database_error
from app.introspection import TableMetadata, introspect_and_validate
from app.query_engine import execute_query, parse_query_params

LOGGER = logging.getLogger("query_api.main")


def _configure_logging(level_name: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level_name, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def create_app(
    *,
    environ: Mapping[str, str] | None = None,
    settings_override: RuntimeSettings | None = None,
    source_config_override: SourceConfig | None = None,
    db_override: QueryDatabase | None = None,
    table_meta_override: TableMetadata | None = None,
) -> FastAPI:
    """Create a Generic Query API (or optional Batch API) FastAPI instance."""
    settings = settings_override or RuntimeSettings.from_env(environ)
    _configure_logging(settings.log_level)

    source_config: SourceConfig | None = None
    if settings.service_mode == "query":
        if source_config_override is not None:
            source_config = source_config_override
        else:
            assert settings.config_path is not None
            source_config = SourceConfig.from_file(settings.config_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.source_config = source_config

        if settings.service_mode == "query":
            assert source_config is not None
            db = db_override or QueryDatabase(settings)
            app.state.db = db
            if db_override is None:
                db.open()
            try:
                if table_meta_override is not None:
                    app.state.table_metadata = table_meta_override
                else:
                    app.state.table_metadata = introspect_and_validate(db, source_config)
            except Exception:
                if db_override is None:
                    db.close()
                raise
            LOGGER.info(
                "Generic Query API ready (source=%s, endpoint=%s, table=%s.%s)",
                source_config.source_name,
                source_config.endpoint,
                source_config.db_schema,
                source_config.db_table,
            )
            try:
                yield
            finally:
                if db_override is None:
                    db.close()
        else:
            app.state.s3_client = create_s3_client(settings)
            LOGGER.info(
                "Generic Batch Mode ready (dataset=%s, bucket=%s)",
                settings.batch_dataset,
                settings.s3_bucket,
            )
            yield

    title = (
        f"Synthetic Generic Query API — {source_config.source_name}"
        if source_config
        else f"Synthetic Generic Batch API — {settings.batch_dataset}"
    )
    app = FastAPI(title=title, version="2.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.source_config = source_config

    @app.get("/live")
    def liveness() -> dict[str, Any]:
        return {
            "status": "alive",
            "service_mode": settings.service_mode,
            "source": source_config.source_name if source_config else settings.batch_dataset,
        }

    @app.get("/health")
    def readiness(request: Request) -> JSONResponse:
        if settings.service_mode == "query":
            db: QueryDatabase | None = getattr(request.app.state, "db", None)
            meta: TableMetadata | None = getattr(request.app.state, "table_metadata", None)
            if db is None or meta is None:
                return JSONResponse(
                    status_code=503,
                    content={"status": "not_ready", "database": "uninitialized"},
                )
            try:
                db.check_connection()
            except Exception as exc:
                code = classify_database_error(exc)
                return JSONResponse(
                    status_code=503,
                    content={"status": "not_ready", "database": "unavailable", "code": code},
                )
            assert source_config is not None
            return JSONResponse(
                status_code=200,
                content={
                    "status": "healthy",
                    "service_mode": "query",
                    "source": source_config.source_name,
                    "endpoint": source_config.endpoint,
                    "database": "connected",
                    "table": meta.summary(),
                },
            )

        # Batch mode readiness: verify bucket is reachable
        s3 = getattr(request.app.state, "s3_client", None)
        if s3 is None:
            return JSONResponse(status_code=503, content={"status": "not_ready", "storage": "uninitialized"})
        try:
            s3.head_bucket(Bucket=settings.s3_bucket)
        except Exception:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "storage": "unavailable", "bucket": settings.s3_bucket},
            )
        return JSONResponse(
            status_code=200,
            content={
                "status": "healthy",
                "service_mode": "batch",
                "dataset": settings.batch_dataset,
                "storage": "connected",
                "bucket": settings.s3_bucket,
            },
        )

    if settings.service_mode == "query":
        assert source_config is not None

        def query_handler(request: Request) -> dict[str, Any]:
            db: QueryDatabase = request.app.state.db
            meta: TableMetadata = request.app.state.table_metadata
            parsed = parse_query_params(request.query_params, source_config, meta)
            try:
                return execute_query(db, source_config, parsed)
            except HTTPException:
                raise
            except Exception as exc:
                code = classify_database_error(exc)
                LOGGER.error("Database query error (%s) on source '%s'", code, source_config.source_name)
                if code == "DATABASE_BUSY":
                    raise HTTPException(
                        status_code=503,
                        detail={"code": "DATABASE_BUSY", "message": "Database connection pool is busy"},
                    ) from None
                if code == "QUERY_TIMEOUT":
                    raise HTTPException(
                        status_code=503,
                        detail={"code": "QUERY_TIMEOUT", "message": "Query execution exceeded statement timeout"},
                    ) from None
                if code == "DATABASE_UNAVAILABLE":
                    raise HTTPException(
                        status_code=503,
                        detail={"code": "DATABASE_UNAVAILABLE", "message": "Database is temporarily unavailable"},
                    ) from None
                raise HTTPException(
                    status_code=500,
                    detail={"code": "INTERNAL_ERROR", "message": "Unexpected internal error"},
                ) from None

        all_paths = [source_config.endpoint, *source_config.alias_endpoints]
        for path in all_paths:
            app.add_api_route(
                path,
                query_handler,
                methods=["GET"],
                dependencies=[Depends(verify_bearer_token)],
                name=f"query_{source_config.source_name}_{path.strip('/').replace('/', '_') or 'root'}",
            )
    else:
        app.include_router(build_batch_router(settings))

    return app


def get_app() -> FastAPI:
    """Factory entry point for uvicorn --factory app.main:get_app."""
    return create_app()
