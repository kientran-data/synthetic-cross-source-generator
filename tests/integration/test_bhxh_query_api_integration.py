"""Persistent opt-in HTTP integration test suite for BHXH Query API (Task 04D.06).

Usage (explicit opt-in required; never connects to the main database):
    RUN_BHXH_INTEGRATION_TESTS=1 \
    BHXH_TEST_API_URL=http://127.0.0.1:8006 \
    BHXH_TEST_BEARER_TOKEN=<token> \
    python -B tests/integration/test_bhxh_query_api_integration.py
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

EXPECTED_26_FIELDS: tuple[str, ...] = (
    "insurance_start_date",
    "medical_facility_code",
    "initial_care_facility",
    "insurance_agency_name",
    "full_name",
    "date_of_birth",
    "gender",
    "insurance_number",
    "health_insurance_number",
    "ethnicity",
    "residence_commune",
    "residence_province",
    "residence_commune_old",
    "residence_district_old",
    "residence_province_old",
    "residence_commune_new",
    "residence_province_new",
    "residence_address_old",
    "residence_address_new",
    "identity_document_number",
    "identity_document_type",
    "nationality",
    "insurance_salary",
    "occupation",
    "employer_name",
    "employer_tax_token",
)

FORBIDDEN_GT_FIELDS = frozenset(
    {
        "person_id",
        "vehicle_id",
        "registered_owner_person_id",
        "trip_id",
        "insurance_record_id",
        "source_row_index",
        "match_type",
    }
)

RUN_OPT_IN = os.getenv("RUN_BHXH_INTEGRATION_TESTS", "").strip() == "1"


@unittest.skipUnless(
    RUN_OPT_IN,
    "Set RUN_BHXH_INTEGRATION_TESTS=1 with BHXH_TEST_API_URL and BHXH_TEST_BEARER_TOKEN to run.",
)
class TestBHXHQueryAPIIntegration(unittest.TestCase):
    """Reusable HTTP integration suite against an isolated running BHXH Query API."""

    base_url: str
    bearer_token: str

    @classmethod
    def setUpClass(cls) -> None:
        base_url = os.getenv("BHXH_TEST_API_URL", "").strip().rstrip("/")
        token = os.getenv("BHXH_TEST_BEARER_TOKEN", "")
        if not base_url:
            raise RuntimeError(
                "Missing BHXH_TEST_API_URL while RUN_BHXH_INTEGRATION_TESTS=1"
            )
        if not token or len(token) < 32:
            raise RuntimeError(
                "Missing or invalid BHXH_TEST_BEARER_TOKEN while RUN_BHXH_INTEGRATION_TESTS=1"
            )
        cls.base_url = base_url
        cls.bearer_token = token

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
                body = json.loads(resp.read().decode("utf-8"))
                return resp.status, hdrs, body
        except urllib.error.HTTPError as exc:
            hdrs = {k.lower(): v for k, v in exc.headers.items()}
            body = json.loads(exc.read().decode("utf-8"))
            return exc.code, hdrs, body

    def _auth(self, scheme: str = "Bearer") -> dict[str, str]:
        return {"Authorization": f"{scheme} {self.bearer_token}"}

    def test_01_liveness_and_readiness(self) -> None:
        st_live, _, body_live = self._http_get("/live")
        self.assertEqual(st_live, 200)
        self.assertEqual(body_live, {"status": "ok", "service": "bhxh-query-api"})

        st_health, _, body_health = self._http_get("/health")
        self.assertEqual(st_health, 200)
        self.assertEqual(
            body_health,
            {"status": "ok", "database": "connected", "schema": "ready"},
        )

    def test_02_bearer_authentication_and_scheme_case(self) -> None:
        params = {"province": "Thành phố Hồ Chí Minh", "page_size": 1}

        for scheme in ("Bearer", "bearer", "BEARER"):
            st, _, body = self._http_get("/api/v1/bhxh", params=params, headers=self._auth(scheme))
            self.assertEqual(st, 200, f"Expected 200 for scheme={scheme}")
            self.assertEqual(body["count"], 1)

        bad_headers = [
            {},
            {"Authorization": f"Bearer {self.bearer_token.swapcase()}"},
            {"Authorization": "Bearer wrong-token-value"},
            {"Authorization": f"Basic {self.bearer_token}"},
            {"X-API-Key": self.bearer_token},
        ]
        for hdrs in bad_headers:
            st, rh, body = self._http_get("/api/v1/bhxh", params=params, headers=hdrs)
            self.assertEqual(st, 401)
            self.assertEqual(rh.get("www-authenticate"), "Bearer")
            self.assertEqual(body["detail"]["code"], "UNAUTHORIZED")
            self.assertNotIn(self.bearer_token, json.dumps(body))

    def test_03_date_province_combined_and_unknown_filters(self) -> None:
        st, _, b_from = self._http_get("/api/v1/bhxh", params={"from_date": "2026-01-01", "page_size": 5}, headers=self._auth())
        self.assertEqual(st, 200)
        self.assertEqual(b_from["total_records"], 2947)

        st, _, b_to = self._http_get("/api/v1/bhxh", params={"to_date": "2010-01-31", "page_size": 5}, headers=self._auth())
        self.assertEqual(st, 200)
        self.assertEqual(b_to["total_records"], 135)

        st, _, b_eq = self._http_get("/api/v1/bhxh", params={"from_date": "2010-01-01", "to_date": "2010-01-01"}, headers=self._auth())
        self.assertEqual(st, 200)
        self.assertEqual(b_eq["total_records"], 4)
        self.assertTrue(all(r["insurance_start_date"] == "2010-01-01" for r in b_eq["data"]))

        st, _, b_hn = self._http_get("/api/v1/bhxh", params={"province": "Thành phố Hà Nội", "page_size": 5}, headers=self._auth())
        self.assertEqual(st, 200)
        self.assertEqual(b_hn["total_records"], 1655)

        st, _, b_dn = self._http_get("/api/v1/bhxh", params={"province": "Thành phố Đồng Nai", "page_size": 5}, headers=self._auth())
        self.assertEqual(st, 200)
        self.assertEqual(b_dn["total_records"], 1246)

        st, _, b_unk = self._http_get("/api/v1/bhxh", params={"province": "Tỉnh Không Tồn Tại"}, headers=self._auth())
        self.assertEqual(st, 200)
        self.assertEqual(b_unk["total_records"], 0)
        self.assertEqual(b_unk["total_pages"], 0)
        self.assertEqual(b_unk["count"], 0)
        self.assertFalse(b_unk["has_next"])
        self.assertEqual(b_unk["data"], [])

    def test_04_invalid_inputs_duplicates_and_hardening(self) -> None:
        st, _, body = self._http_get("/api/v1/bhxh", headers=self._auth())
        self.assertEqual(st, 400)
        self.assertEqual(body["detail"]["code"], "FILTER_REQUIRED")

        invalid_cases = [
            ("from_date=2026-01-01&to_date=2025-01-01", "INVALID_DATE_RANGE"),
            ("from_date=2025-02-30", "VALIDATION_ERROR"),
            ("from_date=2025-01-01T00:00:00", "VALIDATION_ERROR"),
            ("province=", "VALIDATION_ERROR"),
            ("province=Hanoi%00NullByte", "VALIDATION_ERROR"),
            ("from_date=2025-01-01&unknown_probe=do_not_echo", "VALIDATION_ERROR"),
            ("from_date=2025-01-01&page=1&page=2", "VALIDATION_ERROR"),
            ("from_date=2025-01-01&page=0", "VALIDATION_ERROR"),
            ("from_date=2025-01-01&page=-1", "VALIDATION_ERROR"),
            ("from_date=2025-01-01&page=1.5", "VALIDATION_ERROR"),
            ("from_date=2025-01-01&page=1e5", "VALIDATION_ERROR"),
            (urlencode({"from_date": "2025-01-01", "page": "١"}), "VALIDATION_ERROR"),
            (f"from_date=2025-01-01&page={'9' * 100}", "VALIDATION_ERROR"),
            (f"from_date=2025-01-01&page={'9' * 5000}", "VALIDATION_ERROR"),
            ("from_date=2025-01-01&page=999999999999999999&page_size=50", "VALIDATION_ERROR"),
            ("from_date=2025-01-01&page_size=0", "VALIDATION_ERROR"),
            ("from_date=2025-01-01&page_size=101", "VALIDATION_ERROR"),
        ]
        for raw_qs, exp_code in invalid_cases:
            st, _, body = self._http_get("/api/v1/bhxh", raw_qs=raw_qs, headers=self._auth())
            self.assertEqual(st, 422, f"raw_qs={raw_qs[:40]} got {st}: {body}")
            self.assertEqual(body["detail"]["code"], exp_code)
            self.assertNotIn("do_not_echo", json.dumps(body))

    def test_05_sql_injection_protection(self) -> None:
        for payload in ("' OR '1'='1", "Thành phố Hà Nội'; SELECT 1; --"):
            st, _, body = self._http_get(
                "/api/v1/bhxh",
                params={"province": payload},
                headers=self._auth(),
            )
            self.assertEqual(st, 200)
            self.assertEqual(body["total_records"], 0)
            self.assertEqual(body["data"], [])

    def test_06_verified_339_record_pagination_and_ordering(self) -> None:
        base = {
            "province": "Thành phố Hồ Chí Minh",
            "from_date": "2025-01-01",
            "to_date": "2026-09-30",
            "page_size": 50,
        }

        all_pks: list[tuple[str, str, str]] = []
        for pg in range(1, 8):
            st, _, body = self._http_get("/api/v1/bhxh", params={**base, "page": pg}, headers=self._auth())
            self.assertEqual(st, 200)
            self.assertEqual(body["page"], pg)
            self.assertEqual(body["page_size"], 50)
            self.assertEqual(body["total_records"], 339)
            self.assertEqual(body["total_pages"], 7)
            expected_count = 39 if pg == 7 else 50
            self.assertEqual(body["count"], expected_count)
            self.assertEqual(len(body["data"]), expected_count)
            self.assertEqual(body["has_next"], pg < 7)
            for row in body["data"]:
                all_pks.append(
                    (row["insurance_number"], row["insurance_start_date"], row["employer_tax_token"])
                )

        # Page beyond final page & very large valid page
        for oob_page in (8, 1000000):
            st, _, body = self._http_get("/api/v1/bhxh", params={**base, "page": oob_page}, headers=self._auth())
            self.assertEqual(st, 200)
            self.assertEqual(body["page"], oob_page)
            self.assertEqual(body["count"], 0)
            self.assertEqual(body["total_records"], 339)
            self.assertEqual(body["total_pages"], 7)
            self.assertFalse(body["has_next"])
            self.assertEqual(body["data"], [])

        # Zero overlap and deterministic global order across all 339 records
        self.assertEqual(len(all_pks), 339)
        self.assertEqual(len(set(all_pks)), 339)
        for i in range(len(all_pks) - 1):
            cur, nxt = all_pks[i], all_pks[i + 1]
            ordered = (cur[1] > nxt[1]) or (cur[1] == nxt[1] and (cur[0], cur[2]) < (nxt[0], nxt[2]))
            self.assertTrue(ordered, f"Deterministic order violated at index {i}")

    def test_07_response_schema_precision_leading_zeros_and_openapi(self) -> None:
        st, _, body = self._http_get(
            "/api/v1/bhxh",
            params={
                "province": "Thành phố Hồ Chí Minh",
                "from_date": "2025-01-01",
                "to_date": "2026-09-30",
                "page": 1,
                "page_size": 50,
            },
            headers=self._auth(),
        )
        self.assertEqual(st, 200)
        self.assertEqual(len(body["data"]), 50)
        for row in body["data"]:
            self.assertEqual(tuple(row.keys()), EXPECTED_26_FIELDS)
            self.assertTrue(FORBIDDEN_GT_FIELDS.isdisjoint(row.keys()))
            self.assertRegex(row["insurance_start_date"], r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
            self.assertRegex(row["date_of_birth"], r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
            self.assertIsInstance(row["insurance_salary"], str)
            self.assertRegex(row["insurance_salary"], r"^[0-9]+\.[0-9]{2}$")
            self.assertRegex(row["identity_document_number"], r"^0[0-9]{11}$")
            self.assertRegex(row["insurance_number"], r"^[0-9]{10}$")
            self.assertRegex(row["employer_tax_token"], r"^[0-9]{10}$")

        st_oa, _, oa = self._http_get("/openapi.json")
        self.assertEqual(st_oa, 200)
        schemas = oa.get("components", {}).get("schemas", {})
        rec_props = schemas.get("SocialInsuranceRecord", {}).get("properties", {})
        self.assertEqual(len(rec_props), 26)
        self.assertEqual(rec_props["insurance_start_date"].get("format"), "date")
        self.assertEqual(rec_props["insurance_salary"].get("type"), "string")
        self.assertIn("HTTPBearer", oa.get("components", {}).get("securitySchemes", {}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
