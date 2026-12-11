"""Unit & negative tests for Generic Config-Driven Query API (V2)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys
from typing import Any

from fastapi.testclient import TestClient
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
QUERY_API_DIR = str(REPO_ROOT / "services" / "query_api")
if QUERY_API_DIR not in sys.path:
    sys.path.insert(0, QUERY_API_DIR)

# Ensure fresh app namespace for query_api
for mod_name in list(sys.modules):
    if mod_name == "app" or mod_name.startswith("app."):
        del sys.modules[mod_name]

from app.config_loader import RuntimeSettings, SourceConfig, parse_auth_tokens  # noqa: E402
from app.introspection import ColumnMetadata, SchemaValidationError, TableMetadata, introspect_and_validate  # noqa: E402
from app.main import create_app  # noqa: E402

TOKEN_A = "token-primary-v2-alpha-0123456789"
TOKEN_B = "token-secondary-v2-beta-9876543210"


class FakeCursor:
    def __init__(self, script: list[dict[str, Any]]) -> None:
        self._script = script
        self.executed: list[tuple[Any, Any]] = []
        self._last_rows: list[dict[str, Any]] = []

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, stmt: Any, params: Any = None) -> None:
        self.executed.append((stmt, params))
        sql_str = str(stmt)
        if "SET TRANSACTION" in sql_str:
            self._last_rows = []
            return
        if self._script:
            step = self._script.pop(0)
            if "raise" in step:
                raise step["raise"]
            self._last_rows = step.get("rows", [])
        else:
            self._last_rows = []

    def fetchone(self) -> dict[str, Any] | None:
        return self._last_rows[0] if self._last_rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._last_rows)


class FakeConn:
    def __init__(self, cursor: FakeCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> FakeCursor:
        return self._cursor


class FakeDB:
    def __init__(self, script: list[dict[str, Any]]) -> None:
        self.cursor = FakeCursor(script)
        self.check_called = False

    @property
    def is_open(self) -> bool:
        return True

    @contextmanager
    def connection(self):
        yield FakeConn(self.cursor)

    @contextmanager
    def read_only_repeatable_read_transaction(self):
        yield FakeConn(self.cursor)

    def check_connection(self) -> None:
        self.check_called = True


def _make_settings(config_path: Path | None = None) -> RuntimeSettings:
    return RuntimeSettings(
        service_mode="query",
        auth_tokens=(TOKEN_A, TOKEN_B),
        config_path=config_path,
        db_host="localhost",
        db_port=5432,
        db_name="synthetic_db",
        db_user="ro_user",
        db_password="secret-password",
    )


def test_real_bhxh_and_camera_configs_load() -> None:
    bhxh = SourceConfig.from_file(REPO_ROOT / "configs" / "bhxh.json")
    cam = SourceConfig.from_file(REPO_ROOT / "configs" / "camera.json")
    assert bhxh.source_name == "bhxh"
    assert len(bhxh.output_fields) == 26
    assert cam.source_name == "camera"
    assert len(cam.output_fields) == 21


def test_config_rejects_sql_injection_and_invalid_tokens() -> None:
    bad = {
        "config_version": 1,
        "source_name": "evil",
        "endpoint": "/api/v1/evil",
        "database": {"schema": "public", "table": "users; DROP TABLE users;--"},
        "input_parameters": [{"name": "id", "column": "id", "type": "integer", "operator": "eq"}],
        "output_fields": ["id"],
        "order_by": [{"column": "id", "direction": "asc"}],
    }
    with pytest.raises(ValueError, match="Invalid SQL identifier"):
        SourceConfig.from_dict(bad)

    with pytest.raises(ValueError):
        parse_auth_tokens("not-json")
    with pytest.raises(ValueError):
        parse_auth_tokens("[]")
    with pytest.raises(ValueError):
        parse_auth_tokens('["short"]')


def test_introspection_fail_closed_on_missing_table_and_type_mismatch() -> None:
    cfg = SourceConfig.from_dict(
        {
            "config_version": 1,
            "source_name": "items",
            "endpoint": "/api/v1/items",
            "database": {"schema": "public", "table": "items"},
            "input_parameters": [{"name": "min_qty", "column": "qty", "type": "integer", "operator": "gte"}],
            "output_fields": ["id", "qty"],
            "order_by": [{"column": "id", "direction": "asc"}],
        }
    )

    # Missing table
    db_missing = FakeDB([{"rows": []}])
    with pytest.raises(SchemaValidationError, match="does not exist"):
        introspect_and_validate(db_missing, cfg)  # type: ignore[arg-type]

    # Type mismatch: qty is text in PostgreSQL, integer in config
    db_mismatch = FakeDB(
        [
            {"rows": [{"oid": 1001}]},
            {
                "rows": [
                    {"column_name": "id", "pg_type": "int4", "formatted_type": "integer", "not_null": True},
                    {"column_name": "qty", "pg_type": "text", "formatted_type": "text", "not_null": True},
                ]
            },
            {"rows": [{"column_name": "id"}]},
        ]
    )
    with pytest.raises(SchemaValidationError, match="Type mismatch"):
        introspect_and_validate(db_mismatch, cfg)  # type: ignore[arg-type]


def test_generic_third_table_zero_code_change_and_multi_token_auth() -> None:
    """Prove any arbitrary PostgreSQL table works purely from config.json."""
    products_cfg = SourceConfig.from_dict(
        {
            "config_version": 1,
            "source_name": "products",
            "endpoint": "/api/v1/products",
            "database": {"schema": "public", "table": "products"},
            "input_parameters": [
                {"name": "category", "column": "category", "type": "string", "operator": "eq"},
                {"name": "min_price", "column": "price", "type": "decimal", "operator": "gte"},
                {"name": "max_price", "column": "price", "type": "decimal", "operator": "lte", "range_start_param": "min_price"},
                {"name": "in_stock", "column": "in_stock", "type": "boolean", "operator": "eq"},
            ],
            "output_fields": [
                "product_id",
                {"column": "product_name", "alias": "name"},
                "price",
                "in_stock",
                "created_date",
            ],
            "pagination": {"enabled": True, "default_page_size": 10, "max_page_size": 50, "supports_cursor": True},
            "order_by": [{"column": "product_id", "direction": "asc"}],
        }
    )
    meta = TableMetadata(
        schema="public",
        table="products",
        columns={
            "product_id": ColumnMetadata("product_id", "int4", "integer", True),
            "category": ColumnMetadata("category", "text", "text", True),
            "product_name": ColumnMetadata("product_name", "text", "text", True),
            "price": ColumnMetadata("price", "numeric", "numeric(10,2)", True),
            "in_stock": ColumnMetadata("in_stock", "bool", "boolean", True),
            "created_date": ColumnMetadata("created_date", "date", "date", True),
        },
        primary_key=("product_id",),
    )

    fake_db = FakeDB(
        [
            {"rows": [{"total_records": 3}]},
            {
                "rows": [
                    {
                        "product_id": 10,
                        "name": "Sensor A",
                        "price": Decimal("125.50"),
                        "in_stock": True,
                        "created_date": date(2026, 5, 1),
                    },
                    {
                        "product_id": 11,
                        "name": "Sensor B",
                        "price": Decimal("250.00"),
                        "in_stock": True,
                        "created_date": date(2026, 5, 2),
                    },
                ]
            },
            # Second call in cursor mode (LIMIT page_size + 1)
            {
                "rows": [
                    {
                        "product_id": 12,
                        "name": "Sensor C",
                        "price": Decimal("300.00"),
                        "in_stock": True,
                        "created_date": date(2026, 5, 3),
                    }
                ]
            },
        ]
    )

    app = create_app(
        settings_override=_make_settings(),
        source_config_override=products_cfg,
        db_override=fake_db,  # type: ignore[arg-type]
        table_meta_override=meta,
    )

    with TestClient(app) as client:
        # 1. Missing token -> 401
        r0 = client.get("/api/v1/products?category=iot")
        assert r0.status_code == 401
        assert r0.json()["detail"]["code"] == "UNAUTHORIZED"

        # 2. Filter required -> 400
        r1 = client.get("/api/v1/products", headers={"Authorization": f"Bearer {TOKEN_A}"})
        assert r1.status_code == 400
        assert r1.json()["detail"]["code"] == "FILTER_REQUIRED"

        # 3. Unknown parameter -> 422
        r2 = client.get("/api/v1/products?category=iot&hack=1", headers={"Authorization": f"Bearer {TOKEN_A}"})
        assert r2.status_code == 422

        # 4. Invalid range -> 422 INVALID_DATE_RANGE
        r3 = client.get(
            "/api/v1/products?min_price=500&max_price=100",
            headers={"Authorization": f"Bearer {TOKEN_A}"},
        )
        assert r3.status_code == 422
        assert r3.json()["detail"]["code"] == "INVALID_DATE_RANGE"

        # 5. Valid offset page 1 using TOKEN_B + SQLi string safely bound as parameter
        sqli = "iot' OR '1'='1"
        r4 = client.get(
            "/api/v1/products",
            params={"category": sqli, "in_stock": "true", "page": "1", "page_size": "2"},
            headers={"Authorization": f"Bearer {TOKEN_B}"},
        )
        assert r4.status_code == 200
        body = r4.json()
        assert body["total_records"] == 3
        assert body["total_pages"] == 2
        assert body["has_next"] is True
        assert body["next_cursor"] is not None
        assert body["data"][0]["price"] == "125.50"
        assert body["data"][0]["created_date"] == "2026-05-01"
        # Verify SQL injection string was bound in params, never interpolated into SQL
        assert any(params and sqli in params for _, params in fake_db.cursor.executed)

        # 6. Cursor mismatch with different filter -> 422
        r5 = client.get(
            "/api/v1/products",
            params={"category": "other", "in_stock": "true", "cursor": body["next_cursor"]},
            headers={"Authorization": f"Bearer {TOKEN_A}"},
        )
        assert r5.status_code == 422

        # 7. Valid cursor follow-up -> 200 without COUNT(*)
        r6 = client.get(
            "/api/v1/products",
            params={"category": sqli, "in_stock": "true", "page_size": "2", "cursor": body["next_cursor"]},
            headers={"Authorization": f"Bearer {TOKEN_A}"},
        )
        assert r6.status_code == 200
        body2 = r6.json()
        assert body2["page"] is None
        assert body2["total_records"] is None
        assert body2["has_next"] is False
        assert body2["count"] == 1
        assert body2["data"][0]["product_id"] == 12

        # 8. Health endpoint
        rh = client.get("/health")
        assert rh.status_code == 200
        assert rh.json()["status"] == "healthy"
        assert fake_db.check_called is True


def test_camera_vn_date_only_upper_exclusive_semantics() -> None:
    """Verify configs/camera.json reproduces exact VN-day [start, next_day) UTC semantics without hardcoding."""
    cam_cfg = SourceConfig.from_file(REPO_ROOT / "configs" / "camera.json")
    cols = {
        f.column: ColumnMetadata(f.column, "timestamptz" if "at" in f.column else "text", "text", False)
        for f in cam_cfg.output_fields
    }
    meta = TableMetadata(schema="public", table="camera_observations", columns=cols, primary_key=("observation_id",))
    fake_db = FakeDB([{"rows": [{"total_records": 0}]}])

    app = create_app(
        settings_override=_make_settings(),
        source_config_override=cam_cfg,
        db_override=fake_db,  # type: ignore[arg-type]
        table_meta_override=meta,
    )
    with TestClient(app) as client:
        r = client.get(
            "/api/v1/camera/observations",
            params={"observed_at_from": "2026-10-20", "observed_at_to": "2026-10-20"},
            headers={"Authorization": f"Bearer {TOKEN_A}"},
        )
        assert r.status_code == 200
        # 2026-10-20 00:00+07 -> 2026-10-19T17:00:00Z ; upper exclusive 2026-10-21 00:00+07 -> 2026-10-20T17:00:00Z
        _, bound_params = fake_db.cursor.executed[0]
        assert bound_params == [
            datetime(2026, 10, 19, 17, 0, tzinfo=timezone.utc),
            datetime(2026, 10, 20, 17, 0, tzinfo=timezone.utc),
        ]
