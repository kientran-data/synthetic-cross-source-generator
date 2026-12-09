"""Legacy v1 regression unit tests for Camera Query API (STEP-05)."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import pathlib
import sys
from typing import Any
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

os.environ.setdefault("CAMERA_QUERY_API_KEY", "LegacyV1TestKey_0123456789abcdef")

from _service_loader import load_service_modules  # noqa: E402

_cam_mods = load_service_modules("camera_query_api")
cam_main = _cam_mods["main"]
CameraV2Settings = _cam_mods["v2_config"].CameraV2Settings
is_v2_enabled = _cam_mods["v2_config"].is_v2_enabled


async def _asgi_get(
    app: Any,
    path: str,
    *,
    query_string: str = "",
    headers: list[tuple[str, str]] | None = None,
) -> tuple[int, dict[str, Any]]:
    status_code = 0
    chunks: list[bytes] = []
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        nonlocal status_code
        if msg["type"] == "http.response.start":
            status_code = int(msg["status"])
        elif msg["type"] == "http.response.body":
            chunks.append(msg.get("body", b""))

    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or [])]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string.encode("utf-8"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 0),
        "server": ("127.0.0.1", 8002),
    }
    await app(scope, receive, send)
    return status_code, json.loads(b"".join(chunks).decode("utf-8"))


def _sample_db_row() -> dict[str, Any]:
    return {
        "observation_id": "OBS0000001",
        "camera_id": "CAM_HN_PVD_01",
        "location_code": "LOC_CAM_0001",
        "camera_name": "Camera Phạm Văn Đồng 01",
        "road_name": "Đường Phạm Văn Đồng",
        "province_name": "Thành phố Hà Nội",
        "latitude": 21.0521,
        "longitude": 105.7812,
        "observed_at": datetime(2026, 10, 22, 1, 15, 30, tzinfo=timezone.utc),
        "detected_plate_number": "30A12345",
        "detected_plate_color": "Trắng",
        "detected_vehicle_type": "Ô tô",
        "confidence_score": 0.965,
        "speed_kph": 42.5,
        "lane_number": 2,
        "image_snapshot_path": "synthetic://camera-ai/2026/10/22/CAM_HN_PVD_01/OBS0000001/frame.jpg",
        "observation_direction": "Bắc → Nam",
        "camera_location_address": "Đường Phạm Văn Đồng, Thành phố Hà Nội",
        "camera_managing_agency": "Phòng CSGT Công an TP Hà Nội",
        "source_updated_at": datetime(2026, 10, 22, 1, 16, 45, tzinfo=timezone.utc),
        "plate_crop_image_path": "synthetic://camera-ai/2026/10/22/CAM_HN_PVD_01/OBS0000001/plate_crop.jpg",
    }


class FakeLegacyCursor:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows
        self._last_sql = ""

    def __enter__(self) -> FakeLegacyCursor:
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self._last_sql = sql

    def fetchone(self) -> dict[str, Any]:
        return {"?column?": 1}

    def fetchall(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._rows]


class FakeLegacyConnection:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def __enter__(self) -> FakeLegacyConnection:
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def cursor(self) -> FakeLegacyCursor:
        return FakeLegacyCursor(self._rows)


class FakeV2DB:
    def __init__(self) -> None:
        self.opened = False
        self.closed = False

    def open(self) -> None:
        self.opened = True

    def close(self) -> None:
        self.closed = True

    def check_connection(self) -> None:
        return None

    def check_schema_accessible(self) -> None:
        return None

    @contextmanager
    def read_only_repeatable_read_transaction(self):
        yield None


class TestLegacyCameraV1Regression(unittest.TestCase):
    def test_v2_disabled_by_default_and_no_v2_env_required(self) -> None:
        self.assertFalse(is_v2_enabled({}))
        self.assertFalse(is_v2_enabled({"CAMERA_QUERY_V2_ENABLED": "false"}))
        self.assertTrue(is_v2_enabled({"CAMERA_QUERY_V2_ENABLED": "true"}))
        with self.assertRaises(ValueError):
            is_v2_enabled({"CAMERA_QUERY_V2_ENABLED": "maybe"})

        async def scenario() -> None:
            app = cam_main.create_app(v2_enabled=False)
            async with app.router.lifespan_context(app):
                self.assertFalse(app.state.v2_enabled)
                self.assertIsNone(app.state.v2_db)
                # Standardized /live works without DB access even when v2 is disabled
                st_live, body_live = await _asgi_get(app, "/live")
                self.assertEqual(st_live, 200)
                self.assertEqual(body_live, {"status": "ok", "service": "camera-query-api"})
                # v2 routes must not be accessible when disabled
                st_v2, _ = await _asgi_get(app, "/api/v2/camera/observations", query_string="camera_id=CAM_HN_PVD_01")
                st_v2h, _ = await _asgi_get(app, "/api/v2/camera/health")
                self.assertEqual(st_v2, 404)
                self.assertEqual(st_v2h, 404)

        asyncio.run(scenario())

    def test_v1_health_auth_contract_vn_timestamps_and_errors_preserved(self) -> None:
        api_key = cam_main.CAMERA_QUERY_API_KEY

        async def scenario() -> None:
            app = cam_main.create_app(v2_enabled=False)
            with patch.object(cam_main, "get_connection", return_value=FakeLegacyConnection([_sample_db_row()])):
                async with app.router.lifespan_context(app):
                    # Legacy /health unchanged
                    st_h, body_h = await _asgi_get(app, "/health")
                    self.assertEqual(st_h, 200)
                    self.assertEqual(body_h, {"status": "ok", "database": "connected"})

                    # Missing / invalid X-API-Key -> 401
                    st_no, _ = await _asgi_get(app, "/api/v1/camera/observations", query_string="camera_id=CAM_HN_PVD_01")
                    st_bad, _ = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string="camera_id=CAM_HN_PVD_01",
                        headers=[("X-API-Key", "wrong-key")],
                    )
                    self.assertEqual(st_no, 401)
                    self.assertEqual(st_bad, 401)

                    # Valid v1 request returns count/limit/offset/data & VN DD-MM-YYYY HH:MM:SS timestamps
                    st_ok, body_ok = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string="camera_id=CAM_HN_PVD_01&observed_at_from=2026-10-22&observed_at_to=2026-10-22&limit=20&offset=0",
                        headers=[("X-API-Key", api_key)],
                    )
                    self.assertEqual(st_ok, 200)
                    self.assertEqual(set(body_ok.keys()), {"count", "limit", "offset", "data"})
                    self.assertEqual(body_ok["count"], 1)
                    self.assertEqual(body_ok["limit"], 20)
                    self.assertEqual(body_ok["offset"], 0)
                    self.assertEqual(len(body_ok["data"][0]), 21)
                    # 2026-10-22 01:15:30 UTC == 22-10-2026 08:15:30 VN
                    self.assertEqual(body_ok["data"][0]["observed_at"], "22-10-2026 08:15:30")
                    self.assertEqual(body_ok["data"][0]["source_updated_at"], "22-10-2026 08:16:45")

                    # Legacy FastAPI 422 format preserved (list of errors for missing camera_id / limit=101)
                    st_miss, body_miss = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string="limit=2",
                        headers=[("X-API-Key", api_key)],
                    )
                    self.assertEqual(st_miss, 422)
                    self.assertIsInstance(body_miss["detail"], list)

                    st_lim, body_lim = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string="camera_id=CAM_HN_PVD_01&limit=101",
                        headers=[("X-API-Key", api_key)],
                    )
                    self.assertEqual(st_lim, 422)
                    self.assertIsInstance(body_lim["detail"], list)

                    st_rev, body_rev = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string="camera_id=CAM_HN_PVD_01&observed_at_from=2026-10-26&observed_at_to=2026-10-20",
                        headers=[("X-API-Key", api_key)],
                    )
                    self.assertEqual(st_rev, 422)
                    self.assertEqual(body_rev["detail"], "Invalid time range")

        asyncio.run(scenario())

    def test_v1_continues_working_when_v2_enabled(self) -> None:
        api_key = cam_main.CAMERA_QUERY_API_KEY
        v2_cfg = CameraV2Settings(
            db_host="127.0.0.1",
            db_port=5432,
            db_name="postgres",
            db_user="camera_query_ro",
            db_password="V2TestDbPassword123",
            bearer_token="CameraV2_Bearer_Token_UnitTest_0123456789abcdef",
        )
        fake_v2_db = FakeV2DB()

        async def scenario() -> None:
            app = cam_main.create_app(v2_enabled=True, v2_settings=v2_cfg, v2_db=fake_v2_db)
            with patch.object(cam_main, "get_connection", return_value=FakeLegacyConnection([_sample_db_row()])):
                async with app.router.lifespan_context(app):
                    self.assertTrue(fake_v2_db.opened)
                    st_v1, body_v1 = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string=urlencode({"camera_id": "CAM_HN_PVD_01", "limit": 5}),
                        headers=[("X-API-Key", api_key)],
                    )
                    self.assertEqual(st_v1, 200)
                    self.assertEqual(body_v1["count"], 1)
                    self.assertEqual(body_v1["data"][0]["observed_at"], "22-10-2026 08:15:30")
            self.assertTrue(fake_v2_db.closed)

        asyncio.run(scenario())

    def test_v1_expanded_compatibility_matrix(self) -> None:
        api_key = cam_main.CAMERA_QUERY_API_KEY
        auth = [("X-API-Key", api_key)]

        async def scenario() -> None:
            app = cam_main.create_app(v2_enabled=False)

            with patch.object(cam_main, "get_connection", return_value=FakeLegacyConnection([_sample_db_row()])):
                async with app.router.lifespan_context(app):
                    # Camera ID trimming & default limit=20, offset=0
                    st, body = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string=urlencode({"camera_id": "  CAM_HN_PVD_01  "}),
                        headers=auth,
                    )
                    self.assertEqual(st, 200)
                    self.assertEqual(body["limit"], 20)
                    self.assertEqual(body["offset"], 0)
                    self.assertEqual(body["count"], 1)

                    # Legacy ignores unknown query parameters (backward-compatible FastAPI behavior)
                    st_unk, body_unk = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string="camera_id=CAM_HN_PVD_01&legacy_extra=ignored",
                        headers=auth,
                    )
                    self.assertEqual(st_unk, 200)
                    self.assertEqual(body_unk["count"], 1)

                    # Blank camera_id -> 422 "camera_id cannot be blank"
                    st_blk, body_blk = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string="camera_id=%20%20%20",
                        headers=auth,
                    )
                    self.assertEqual(st_blk, 422)
                    self.assertEqual(body_blk["detail"], "camera_id cannot be blank")

                    # Naive datetime rejected in legacy v1
                    st_naive, _ = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string="camera_id=CAM_HN_PVD_01&observed_at_from=2026-10-22T08:00:00",
                        headers=auth,
                    )
                    self.assertEqual(st_naive, 422)

                    # TZ-aware datetime accepted in legacy v1
                    st_tz, _ = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string=urlencode({"camera_id": "CAM_HN_PVD_01", "observed_at_from": "2026-10-22T08:00:00+07:00"}),
                        headers=auth,
                    )
                    self.assertEqual(st_tz, 200)

                    # Limit & offset boundaries
                    st_l1, _ = await _asgi_get(app, "/api/v1/camera/observations", query_string="camera_id=CAM_HN_PVD_01&limit=1&offset=0", headers=auth)
                    st_l100, _ = await _asgi_get(app, "/api/v1/camera/observations", query_string="camera_id=CAM_HN_PVD_01&limit=100&offset=5", headers=auth)
                    st_l0, _ = await _asgi_get(app, "/api/v1/camera/observations", query_string="camera_id=CAM_HN_PVD_01&limit=0", headers=auth)
                    st_oneg, _ = await _asgi_get(app, "/api/v1/camera/observations", query_string="camera_id=CAM_HN_PVD_01&offset=-1", headers=auth)
                    self.assertEqual((st_l1, st_l100, st_l0, st_oneg), (200, 200, 422, 422))

            # Empty result behavior
            with patch.object(cam_main, "get_connection", return_value=FakeLegacyConnection([])):
                async with app.router.lifespan_context(app):
                    st_emp, body_emp = await _asgi_get(
                        app, "/api/v1/camera/observations",
                        query_string="camera_id=UNKNOWN_CAM_999",
                        headers=auth,
                    )
                    self.assertEqual(st_emp, 200)
                    self.assertEqual(body_emp, {"count": 0, "limit": 20, "offset": 0, "data": []})

        asyncio.run(scenario())

    def test_feature_flag_lifecycle_repeated_cycles_and_openapi(self) -> None:
        v2_cfg = CameraV2Settings(
            db_host="127.0.0.1",
            db_port=5432,
            db_name="postgres",
            db_user="camera_query_ro",
            db_password="V2TestDbPassword123",
            bearer_token="CameraV2_Bearer_Token_UnitTest_0123456789abcdef",
        )

        async def scenario() -> None:
            # 1. Disabled v2 ignores irrelevant invalid v2 env vars & hides v2 routes in OpenAPI
            with patch.dict(
                os.environ,
                {"CAMERA_QUERY_V2_ENABLED": "false", "CAMERA_QUERY_V2_BEARER_TOKEN": "bad", "CAMERA_QUERY_V2_DB_HOST": ""},
                clear=False,
            ):
                app_off = cam_main.create_app()
                async with app_off.router.lifespan_context(app_off):
                    st_oa, oa_off = await _asgi_get(app_off, "/openapi.json")
                    self.assertEqual(st_oa, 200)
                    self.assertIn("/api/v1/camera/observations", oa_off["paths"])
                    self.assertNotIn("/api/v2/camera/observations", oa_off["paths"])
                    self.assertNotIn("/api/v2/camera/health", oa_off["paths"])

            # 2. Repeated lifespan cycles on enabled app do NOT duplicate routes
            fake_db = FakeV2DB()
            app_on = cam_main.create_app(v2_enabled=True, v2_settings=v2_cfg, v2_db=fake_db)
            initial_route_count = len(app_on.routes)
            for _ in range(3):
                async with app_on.router.lifespan_context(app_on):
                    self.assertTrue(fake_db.opened)
                    self.assertEqual(len(app_on.routes), initial_route_count)
                self.assertTrue(fake_db.closed)

            async with app_on.router.lifespan_context(app_on):
                st_oa, oa_on = await _asgi_get(app_on, "/openapi.json")
                self.assertEqual(st_oa, 200)
                self.assertIn("/api/v2/camera/observations", oa_on["paths"])
                self.assertIn("/api/v2/camera/health", oa_on["paths"])
                self.assertIn("HTTPBearer", oa_on.get("components", {}).get("securitySchemes", {}))

            # 3. Startup DB failure cleans up pool & sanitizes exception
            class FailingDB(FakeV2DB):
                def check_connection(self) -> None:
                    raise RuntimeError("raw internal secret V2TestDbPassword123")

            fail_db = FailingDB()
            app_fail = cam_main.create_app(v2_enabled=True, v2_settings=v2_cfg, v2_db=fail_db)
            with self.assertRaises(RuntimeError) as ctx:
                async with app_fail.router.lifespan_context(app_fail):
                    pass
            self.assertTrue(fail_db.closed)
            self.assertNotIn(v2_cfg.db_password, str(ctx.exception))
            self.assertNotIn(v2_cfg.bearer_token, str(ctx.exception))

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main(verbosity=2)
