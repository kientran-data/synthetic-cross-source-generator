"""Persistent opt-in HTTP integration test suite for Camera Query API v1 & v2 (STEP-05).

Usage (explicit opt-in required; never targets the main production-like database):
    RUN_CAMERA_V2_INTEGRATION_TESTS=1 \
    CAMERA_TEST_API_URL=http://127.0.0.1:8002 \
    CAMERA_TEST_V2_BEARER_TOKEN=<v2_token> \
    CAMERA_TEST_V1_API_KEY=<v1_key> \
    python -B tests/integration/test_camera_query_api_v2_integration.py
"""

from __future__ import annotations

import json
import os
import re
from typing import Any
import unittest
import urllib.error
from urllib.parse import urlencode
import urllib.request

EXPECTED_21_FIELDS: tuple[str, ...] = (
    "observation_id",
    "camera_id",
    "location_code",
    "camera_name",
    "road_name",
    "province_name",
    "latitude",
    "longitude",
    "observed_at",
    "detected_plate_number",
    "detected_plate_color",
    "detected_vehicle_type",
    "confidence_score",
    "speed_kph",
    "lane_number",
    "image_snapshot_path",
    "observation_direction",
    "camera_location_address",
    "camera_managing_agency",
    "source_updated_at",
    "plate_crop_image_path",
)

FORBIDDEN_GT_FIELDS = frozenset(
    {
        "person_id",
        "vehicle_id",
        "registered_owner_person_id",
        "trip_id",
        "trip_sequence",
        "road_segment_id",
        "osm_way_id",
        "source_row_index",
    }
)

RUN_OPT_IN = os.getenv("RUN_CAMERA_V2_INTEGRATION_TESTS", "").strip() == "1"


@unittest.skipUnless(
    RUN_OPT_IN,
    "Set RUN_CAMERA_V2_INTEGRATION_TESTS=1 with CAMERA_TEST_API_URL and CAMERA_TEST_V2_BEARER_TOKEN to run.",
)
class TestCameraQueryAPIV2Integration(unittest.TestCase):
    """Reusable HTTP integration suite against an isolated Camera Query API container."""

    base_url: str
    v2_token: str
    v1_api_key: str

    @classmethod
    def setUpClass(cls) -> None:
        base_url = os.getenv("CAMERA_TEST_API_URL", "").strip().rstrip("/")
        v2_token = os.getenv("CAMERA_TEST_V2_BEARER_TOKEN", "")
        v1_key = os.getenv("CAMERA_TEST_V1_API_KEY", "")
        if not base_url:
            raise RuntimeError("Missing CAMERA_TEST_API_URL")
        if not v2_token or len(v2_token) < 32:
            raise RuntimeError("Missing or invalid CAMERA_TEST_V2_BEARER_TOKEN")
        cls.base_url = base_url
        cls.v2_token = v2_token
        cls.v1_api_key = v1_key

    def _http_get(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        raw_qs: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        url = f"{self.base_url}{path}"
        if raw_qs is not None:
            url = f"{url}?{raw_qs}"
        elif params is not None:
            url = f"{url}?{urlencode(params)}"
        req = urllib.request.Request(url, headers=headers or {}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                return resp.status, hdrs, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            hdrs = {k.lower(): v for k, v in exc.headers.items()}
            return exc.code, hdrs, json.loads(exc.read().decode("utf-8"))

    def _v2_auth(self, scheme: str = "Bearer") -> dict[str, str]:
        return {"Authorization": f"{scheme} {self.v2_token}"}

    def test_01_v1_and_v2_health(self) -> None:
        st1, _, b1 = self._http_get("/health")
        self.assertEqual(st1, 200)
        self.assertEqual(b1, {"status": "ok", "database": "connected"})

        st2, _, b2 = self._http_get("/api/v2/camera/health")
        self.assertEqual(st2, 200)
        self.assertEqual(b2, {"status": "ok", "database": "connected", "schema": "ready"})

    def test_02_legacy_v1_still_works_alongside_v2(self) -> None:
        if not self.v1_api_key:
            self.skipTest("CAMERA_TEST_V1_API_KEY not provided")
        st, _, b = self._http_get(
            "/api/v1/camera/observations",
            params={"camera_id": "CAM_HN_PVD_03", "limit": 2, "offset": 0},
            headers={"X-API-Key": self.v1_api_key},
        )
        self.assertEqual(st, 200)
        self.assertEqual(set(b.keys()), {"count", "limit", "offset", "data"})
        self.assertEqual(b["count"], 2)
        self.assertRegex(b["data"][0]["observed_at"], r"^[0-9]{2}-[0-9]{2}-[0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2}$")

    def test_03_v2_authentication(self) -> None:
        params = {"road_name": "Đường Phạm Văn Đồng", "page_size": 1}
        for scheme in ("Bearer", "bearer", "BEARER"):
            st, _, b = self._http_get("/api/v2/camera/observations", params=params, headers=self._v2_auth(scheme))
            self.assertEqual(st, 200)
            self.assertEqual(b["count"], 1)

        bad_hdrs = [
            {},
            {"Authorization": f"Bearer {self.v2_token.swapcase()}"},
            {"Authorization": f"Basic {self.v2_token}"},
        ]
        if self.v1_api_key:
            bad_hdrs.append({"X-API-Key": self.v1_api_key})
        for hdrs in bad_hdrs:
            st, rh, b = self._http_get("/api/v2/camera/observations", params=params, headers=hdrs)
            self.assertEqual(st, 401)
            self.assertEqual(rh.get("www-authenticate"), "Bearer")
            self.assertEqual(b["detail"]["code"], "UNAUTHORIZED")

    def test_04_filtering_time_bounds_and_sqli(self) -> None:
        # Road-only (12,621 in 50K snapshot)
        st, _, b_rd = self._http_get(
            "/api/v2/camera/observations",
            params={"road_name": "Đường Phạm Văn Đồng", "page_size": 10},
            headers=self._v2_auth(),
        )
        self.assertEqual(st, 200)
        self.assertEqual(b_rd["total_records"], 12621)

        # Road + 3 VN days (2026-10-22..2026-10-24) -> exact match with baseline EXPLAIN (5,691)
        st, _, b_rt = self._http_get(
            "/api/v2/camera/observations",
            params={
                "road_name": "Đường Phạm Văn Đồng",
                "observed_at_from": "2026-10-22",
                "observed_at_to": "2026-10-24",
                "page_size": 50,
            },
            headers=self._v2_auth(),
        )
        self.assertEqual(st, 200)
        self.assertEqual(b_rt["total_records"], 5691)
        self.assertEqual(b_rt["total_pages"], 114)

        # Time-only 1 VN day (2026-10-23) -> 7,531
        st, _, b_t1 = self._http_get(
            "/api/v2/camera/observations",
            params={"observed_at_from": "2026-10-23", "observed_at_to": "2026-10-23", "page_size": 10},
            headers=self._v2_auth(),
        )
        self.assertEqual(st, 200)
        self.assertEqual(b_t1["total_records"], 7531)

        # Equivalent explicit +07:00 vs Z bounds
        _, _, b_utc = self._http_get(
            "/api/v2/camera/observations",
            params={"observed_at_from": "2026-10-22T17:00:00Z", "observed_at_to": "2026-10-23T16:59:59Z", "page_size": 5},
            headers=self._v2_auth(),
        )
        _, _, b_vn = self._http_get(
            "/api/v2/camera/observations",
            params={"observed_at_from": "2026-10-23T00:00:00+07:00", "observed_at_to": "2026-10-23T23:59:59+07:00", "page_size": 5},
            headers=self._v2_auth(),
        )
        self.assertEqual(b_utc["total_records"], b_vn["total_records"])

        # Mismatched camera + road & unknown road & SQLi -> empty 200
        for params in (
            {"camera_id": "CAM_HN_PVD_03", "road_name": "Đại lộ Mai Chí Thọ"},
            {"road_name": "Đường Không Tồn Tại"},
            {"road_name": "' OR '1'='1"},
        ):
            st, _, b = self._http_get("/api/v2/camera/observations", params=params, headers=self._v2_auth())
            self.assertEqual(st, 200)
            self.assertEqual(b["total_records"], 0)
            self.assertEqual(b["total_pages"], 0)
            self.assertFalse(b["has_next"])
            self.assertEqual(b["data"], [])

    def test_05_pagination_disjoint_pages_and_oob_optimization(self) -> None:
        base = {
            "camera_id": "CAM_HN_PVD_03",
            "observed_at_from": "2026-10-22",
            "observed_at_to": "2026-10-24",
            "page_size": 50,
        }
        st1, _, p1 = self._http_get("/api/v2/camera/observations", params={**base, "page": 1}, headers=self._v2_auth())
        st2, _, p2 = self._http_get("/api/v2/camera/observations", params={**base, "page": 2}, headers=self._v2_auth())
        self.assertEqual(st1, 200)
        self.assertEqual(st2, 200)
        self.assertEqual(p1["total_records"], p2["total_records"])
        ids1 = {r["observation_id"] for r in p1["data"]}
        ids2 = {r["observation_id"] for r in p2["data"]}
        self.assertTrue(ids1.isdisjoint(ids2))

        last_page = p1["total_pages"]
        _, _, plast = self._http_get("/api/v2/camera/observations", params={**base, "page": last_page}, headers=self._v2_auth())
        self.assertFalse(plast["has_next"])
        self.assertGreater(plast["count"], 0)

        # Out-of-range page and very large page
        for oob in (last_page + 1, 1000000):
            st_o, _, po = self._http_get("/api/v2/camera/observations", params={**base, "page": oob}, headers=self._v2_auth())
            self.assertEqual(st_o, 200)
            self.assertEqual(po["page"], oob)
            self.assertEqual(po["count"], 0)
            self.assertEqual(po["data"], [])
            self.assertFalse(po["has_next"])

    def test_06_validation_and_21_field_contract(self) -> None:
        st, _, b = self._http_get("/api/v2/camera/observations", headers=self._v2_auth())
        self.assertEqual(st, 400)
        self.assertEqual(b["detail"]["code"], "FILTER_REQUIRED")

        for raw_qs, exp_code in (
            ("observed_at_from=2026-10-25&observed_at_to=2026-10-22", "INVALID_DATE_RANGE"),
            ("observed_at_from=2026-10-22T08:00:00", "VALIDATION_ERROR"),
            ("observed_at_to=9999-12-31", "VALIDATION_ERROR"),
            ("observed_at_from=0001-01-01", "VALIDATION_ERROR"),
            (urlencode({"observed_at_from": "0001-01-01T00:00:00+07:00"}), "VALIDATION_ERROR"),
            (urlencode({"observed_at_to": "9999-12-31T23:59:59-07:00"}), "VALIDATION_ERROR"),
            ("observed_at_from=2025-02-29", "VALIDATION_ERROR"),
            (f"observed_at_from=2026-10-22{'0' * 5000}", "VALIDATION_ERROR"),
            (urlencode({"observed_at_from": "٢٠٢٦-١٠-٢٢"}), "VALIDATION_ERROR"),
            ("road_name=Test&limit=10", "VALIDATION_ERROR"),
            ("road_name=Test&page=1&page=2", "VALIDATION_ERROR"),
            (f"road_name=Test&page={'9' * 5000}", "VALIDATION_ERROR"),
        ):
            st, _, b = self._http_get("/api/v2/camera/observations", raw_qs=raw_qs, headers=self._v2_auth())
            self.assertEqual(st, 422)
            self.assertEqual(b["detail"]["code"], exp_code)

        st, _, b = self._http_get(
            "/api/v2/camera/observations",
            params={"camera_id": "CAM_HN_PVD_03", "page": 1, "page_size": 10},
            headers=self._v2_auth(),
        )
        self.assertEqual(st, 200)
        for row in b["data"]:
            self.assertEqual(tuple(row.keys()), EXPECTED_21_FIELDS)
            self.assertTrue(FORBIDDEN_GT_FIELDS.isdisjoint(row.keys()))
            self.assertRegex(row["observed_at"], r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z$")
            self.assertRegex(row["source_updated_at"], r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z$")
            self.assertIsInstance(row["latitude"], float)
            self.assertIsInstance(row["longitude"], float)
            self.assertIsInstance(row["confidence_score"], float)
            self.assertIsInstance(row["speed_kph"], float)
            self.assertIsInstance(row["lane_number"], int)
            self.assertTrue(row["image_snapshot_path"].startswith("synthetic://"))
            self.assertTrue(row["plate_crop_image_path"].startswith("synthetic://"))

        st_oa, _, oa = self._http_get("/openapi.json")
        self.assertEqual(st_oa, 200)
        self.assertIn("/api/v2/camera/observations", oa.get("paths", {}))
        self.assertIn("/api/v2/camera/health", oa.get("paths", {}))
        self.assertIn("HTTPBearer", oa.get("components", {}).get("securitySchemes", {}))
        rec_props = oa.get("components", {}).get("schemas", {}).get("CameraObservationRecord", {}).get("properties", {})
        self.assertEqual(len(rec_props), 21)


if __name__ == "__main__":
    unittest.main(verbosity=2)
