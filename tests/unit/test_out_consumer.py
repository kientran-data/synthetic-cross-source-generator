"""Unit tests for OUT Consumer (UT-007): config, pagination, dedup, invalid responses, checksum/size/retry, file conflicts."""

from __future__ import annotations

import gzip
import hashlib
import json
import pathlib
import sys
import tempfile
from typing import Any
import unittest
from unittest.mock import patch

import httpx

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from _service_loader import ensure_service_package_root  # noqa: E402

ensure_service_package_root("out_consumer")

from out_consumer.batch_consumer import (  # noqa: E402
    BatchDownloadError,
    download_batch,
    list_batches,
)
from out_consumer.config import OutDatabaseSettings, OutSettings  # noqa: E402
from out_consumer.gateway_client import GatewayClientError, NodeGatewayClient  # noqa: E402
from out_consumer.output import safe_artifact_dir  # noqa: E402
from out_consumer.query_consumer import (  # noqa: E402
    BHXH_EXPECTED_COLUMNS,
    CAMERA_EXPECTED_COLUMNS,
    QueryExportError,
    export_bhxh_query,
    export_camera_query,
)

OUT_TOKEN = "OUT_Gateway_Bearer_Token_UnitTest_0123456789abcdef"
VALID_BATCH_UUID = "e85330ce-a987-4e11-8ef7-25a30e0dc2ec"


def _out_settings(data_dir: pathlib.Path, **overrides: Any) -> OutSettings:
    params: dict[str, Any] = {
        "gateway_url": "http://127.0.0.1:8088",
        "gateway_bearer_token": OUT_TOKEN,
        "data_dir": data_dir,
        "max_retries": 2,
        "retry_backoff_seconds": 0.001,
    }
    params.update(overrides)
    return OutSettings(**params)


def _bhxh_row(ins_no: str, start_date: str = "2025-06-15", tax: str = "0102030405") -> dict[str, Any]:
    row = {col: f"v_{col}" for col in BHXH_EXPECTED_COLUMNS}
    row["insurance_number"] = ins_no
    row["insurance_start_date"] = start_date
    row["employer_tax_token"] = tax
    row["date_of_birth"] = "1990-01-01"
    row["insurance_salary"] = "15000000.00"
    return row


def _camera_row(obs_id: str) -> dict[str, Any]:
    row = {col: f"v_{col}" for col in CAMERA_EXPECTED_COLUMNS}
    row["observation_id"] = obs_id
    row["latitude"] = 10.77
    row["longitude"] = 106.70
    row["confidence_score"] = 0.98
    row["speed_kph"] = 45.0
    row["lane_number"] = 1
    row["observed_at"] = "2026-10-22T01:15:30Z"
    row["source_updated_at"] = "2026-10-22T01:16:00Z"
    return row


def _remote_manifest(csv_bytes: bytes, *, dataset: str = "telecom", batch_id: str = VALID_BATCH_UUID) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "batch_id": batch_id,
        "dataset": dataset,
        "filename": "src_telecom_customers.csv" if dataset == "telecom" else "src_vehicle_registrations.csv",
        "format": "csv",
        "content_type": "text/csv",
        "size_bytes": len(csv_bytes),
        "row_count": 2,
        "column_count": 32 if dataset == "telecom" else 28,
        "sha256": hashlib.sha256(csv_bytes).hexdigest(),
        "created_at": "2026-12-09T08:00:00Z",
    }


class TestOutConsumerConfigAndGatewayClient(unittest.TestCase):
    def test_gateway_connection_config_tls_enforcement_and_secret_masking(self) -> None:
        # Local HTTP allowed without flag
        cfg_local = OutSettings.from_env(
            {"OUT_GATEWAY_URL": "http://node-gateway:8000", "OUT_GATEWAY_BEARER_TOKEN": OUT_TOKEN}
        )
        self.assertEqual(cfg_local.gateway_url, "http://node-gateway:8000")
        self.assertNotIn(OUT_TOKEN, repr(cfg_local))

        # Remote HTTP blocked unless explicitly opted in
        with self.assertRaises(ValueError):
            OutSettings.from_env(
                {"OUT_GATEWAY_URL": "http://gateway.remote.example:8088", "OUT_GATEWAY_BEARER_TOKEN": OUT_TOKEN}
            )
        cfg_https = OutSettings.from_env(
            {"OUT_GATEWAY_URL": "https://gateway.remote.example", "OUT_GATEWAY_BEARER_TOKEN": OUT_TOKEN}
        )
        self.assertEqual(cfg_https.gateway_url, "https://gateway.remote.example")

        # URL with embedded credentials or query rejected
        with self.assertRaises(ValueError):
            OutSettings.from_env(
                {"OUT_GATEWAY_URL": "https://user:pass@gateway.example", "OUT_GATEWAY_BEARER_TOKEN": OUT_TOKEN}
            )

        # OUT_DB_* never falls back to source POSTGRES_* env vars
        with self.assertRaises(ValueError):
            OutDatabaseSettings.from_env(
                {
                    "POSTGRES_HOST": "postgres",
                    "POSTGRES_DB": "source_db",
                    "POSTGRES_USER": "admin",
                    "POSTGRES_PASSWORD": "source_password",
                }
            )

        # Safe artifact dir blocks traversal & invalid UUID
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            with self.assertRaises(ValueError):
                safe_artifact_dir(base, "../escape", VALID_BATCH_UUID)
            with self.assertRaises(ValueError):
                safe_artifact_dir(base, "telecom", "not-a-uuid")

    def test_gateway_client_retries_transient_503_and_rejects_invalid_responses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _out_settings(pathlib.Path(tmp))
            attempts = {"count": 0}

            def retry_handler(req: httpx.Request) -> httpx.Response:
                self.assertEqual(req.headers.get("authorization"), f"Bearer {OUT_TOKEN}")
                attempts["count"] += 1
                if attempts["count"] == 1:
                    return httpx.Response(503, json={"detail": {"code": "UPSTREAM_UNAVAILABLE", "message": "busy"}})
                return httpx.Response(200, json={"ok": True})

            with patch("out_consumer.gateway_client.time.sleep", return_value=None):
                with NodeGatewayClient(settings, transport=httpx.MockTransport(retry_handler)) as client:
                    data = client.get_json("/api/v1/test")
                    self.assertEqual(data, {"ok": True})
                    self.assertEqual(attempts["count"], 2)

            # Non-retryable 401 fails immediately without retrying
            auth_calls = {"count": 0}

            def unauth_handler(_req: httpx.Request) -> httpx.Response:
                auth_calls["count"] += 1
                return httpx.Response(401, json={"detail": {"code": "UNAUTHORIZED", "message": "denied"}})

            with NodeGatewayClient(settings, transport=httpx.MockTransport(unauth_handler)) as client:
                with self.assertRaises(GatewayClientError) as ctx:
                    client.get_json("/api/v1/bhxh")
                self.assertEqual(ctx.exception.status_code, 401)
                self.assertEqual(auth_calls["count"], 1)

            # Malformed JSON & non-dict JSON root rejected
            for raw_text in ("not-json", '["a", "b"]'):
                with NodeGatewayClient(
                    settings, transport=httpx.MockTransport(lambda _r, t=raw_text: httpx.Response(200, text=t))
                ) as client:
                    with self.assertRaises(GatewayClientError) as ctx:
                        client.get_json("/api/v1/bhxh")
                    self.assertEqual(ctx.exception.error_code, "INVALID_GATEWAY_RESPONSE")

            # Non-identity Content-Encoding rejected on raw download (OUT-003)
            def gzip_handler(_req: httpx.Request) -> httpx.Response:
                return httpx.Response(200, content=gzip.compress(b"abc"), headers={"Content-Encoding": "gzip"})

            with NodeGatewayClient(settings, transport=httpx.MockTransport(gzip_handler)) as client:
                with self.assertRaises(GatewayClientError) as ctx:
                    client.stream_download(
                        "/api/v1/batches/telecom/id/download",
                        on_open=lambda _r: None,
                        on_chunk=lambda _c: None,
                        on_retry_reset=lambda: None,
                    )
                self.assertEqual(ctx.exception.error_code, "UNEXPECTED_CONTENT_ENCODING")


class TestOutQueryConsumer(unittest.TestCase):
    def test_automatic_multi_page_bhxh_export_and_atomic_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _out_settings(pathlib.Path(tmp))
            pages = {
                "1": {
                    "page": 1,
                    "page_size": 2,
                    "count": 2,
                    "total_records": 3,
                    "total_pages": 2,
                    "has_next": True,
                    "data": [_bhxh_row("0000000001"), _bhxh_row("0000000002")],
                },
                "2": {
                    "page": 2,
                    "page_size": 2,
                    "count": 1,
                    "total_records": 3,
                    "total_pages": 2,
                    "has_next": False,
                    "data": [_bhxh_row("0000000003")],
                },
            }

            def handler(req: httpx.Request) -> httpx.Response:
                self.assertEqual(req.url.path, "/api/v1/bhxh")
                pg = req.url.params["page"]
                return httpx.Response(200, json=pages[pg])

            with NodeGatewayClient(settings, transport=httpx.MockTransport(handler)) as client:
                manifest, run_dir = export_bhxh_query(client, settings, from_date="2025-01-01", page_size=2)

            self.assertEqual(manifest["record_count"], 3)
            self.assertEqual(manifest["page_count"], 2)
            self.assertTrue(manifest["duplicate_check_exact"])
            self.assertEqual(manifest["status"], "completed")
            jsonl_bytes = (run_dir / "data.jsonl").read_bytes()
            self.assertEqual(hashlib.sha256(jsonl_bytes).hexdigest(), manifest["sha256"])
            # Zero leftover .part or SQLite .tmp files
            self.assertEqual(list(run_dir.glob("*.part")), [])
            self.assertEqual(list(run_dir.glob("*.tmp")), [])

    def test_duplicate_record_detection_and_invalid_pagination_responses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _out_settings(pathlib.Path(tmp))

            # Duplicate Camera observation_id across page 1 and page 2 -> DUPLICATE_RECORD_DETECTED
            dup_pages = {
                "1": {
                    "page": 1,
                    "page_size": 1,
                    "count": 1,
                    "total_records": 2,
                    "total_pages": 2,
                    "has_next": True,
                    "data": [_camera_row("OBS_DUP_001")],
                },
                "2": {
                    "page": 2,
                    "page_size": 1,
                    "count": 1,
                    "total_records": 2,
                    "total_pages": 2,
                    "has_next": False,
                    "data": [_camera_row("OBS_DUP_001")],
                },
            }
            with NodeGatewayClient(
                settings, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=dup_pages[r.url.params["page"]]))
            ) as client:
                with self.assertRaises(QueryExportError) as ctx:
                    export_camera_query(client, settings, camera_id="CAM_01", page_size=1)
                self.assertEqual(ctx.exception.error_code, "DUPLICATE_RECORD_DETECTED")
            # No finalized data.jsonl or temp sqlite left behind
            self.assertEqual(list(pathlib.Path(tmp).rglob("*.tmp")), [])
            self.assertEqual(list(pathlib.Path(tmp).rglob("*.part")), [])

            # Missing filter -> FILTER_REQUIRED
            with NodeGatewayClient(settings, transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={}))) as client:
                with self.assertRaises(QueryExportError) as ctx_f:
                    export_bhxh_query(client, settings)
                self.assertEqual(ctx_f.exception.error_code, "FILTER_REQUIRED")

            # Source data drift across pages -> SOURCE_DATA_DRIFT
            drift_pages = {
                "1": {
                    "page": 1,
                    "page_size": 1,
                    "count": 1,
                    "total_records": 2,
                    "total_pages": 2,
                    "has_next": True,
                    "data": [_camera_row("OBS_1")],
                },
                "2": {
                    "page": 2,
                    "page_size": 1,
                    "count": 1,
                    "total_records": 5,
                    "total_pages": 5,
                    "has_next": False,
                    "data": [_camera_row("OBS_2")],
                },
            }
            with NodeGatewayClient(
                settings, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=drift_pages[r.url.params["page"]]))
            ) as client:
                with self.assertRaises(QueryExportError) as ctx_d:
                    export_camera_query(client, settings, camera_id="CAM_01", page_size=1)
                self.assertEqual(ctx_d.exception.error_code, "SOURCE_DATA_DRIFT")

            # Ground Truth column leak rejected
            bad_gt_row = {**_camera_row("OBS_GT"), "vehicle_id": "VEH_LEAK"}
            gt_payload = {
                "page": 1,
                "page_size": 1,
                "count": 1,
                "total_records": 1,
                "total_pages": 1,
                "has_next": False,
                "data": [bad_gt_row],
            }
            with NodeGatewayClient(
                settings, transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=gt_payload))
            ) as client:
                with self.assertRaises(QueryExportError) as ctx_gt:
                    export_camera_query(client, settings, camera_id="CAM_01", page_size=1)
                self.assertEqual(ctx_gt.exception.error_code, "GROUND_TRUTH_LEAK")


class TestOutBatchConsumer(unittest.TestCase):
    def test_batch_list_cursor_loop_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _out_settings(pathlib.Path(tmp))

            def loop_handler(_req: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    200,
                    json={
                        "dataset": "telecom",
                        "count": 1,
                        "has_next": True,
                        "next_token": "same-cursor-forever",
                        "data": [{"batch_id": VALID_BATCH_UUID}],
                    },
                )

            with NodeGatewayClient(settings, transport=httpx.MockTransport(loop_handler)) as client:
                with self.assertRaises(BatchDownloadError) as ctx:
                    list_batches(client, settings, dataset="telecom", all_pages=True)
                self.assertEqual(ctx.exception.error_code, "CURSOR_LOOP")

    def test_batch_checksum_size_interrupted_retry_and_local_conflict_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            settings = _out_settings(tmp_dir)
            csv_bytes = b"msisdn,telco_operator\n0912345678,Vinaphone\n"
            manifest = _remote_manifest(csv_bytes, dataset="telecom", batch_id=VALID_BATCH_UUID)
            valid_sha = manifest["sha256"]

            # 1. Interrupted download on attempt 1 (ReadTimeout) -> resets .part and succeeds on attempt 2
            dl_attempts = {"count": 0}

            def flaky_handler(req: httpx.Request) -> httpx.Response:
                if req.url.path == f"/api/v1/batches/telecom/{VALID_BATCH_UUID}":
                    return httpx.Response(200, json=manifest)
                dl_attempts["count"] += 1
                if dl_attempts["count"] == 1:
                    raise httpx.ReadTimeout("simulated stream interruption")
                return httpx.Response(
                    200,
                    content=csv_bytes,
                    headers={"X-Content-SHA256": valid_sha, "Content-Encoding": "identity"},
                )

            with patch("out_consumer.gateway_client.time.sleep", return_value=None):
                with NodeGatewayClient(settings, transport=httpx.MockTransport(flaky_handler)) as client:
                    local_m, batch_dir = download_batch(client, settings, dataset="telecom", batch_id=VALID_BATCH_UUID)
            self.assertEqual(dl_attempts["count"], 2)
            self.assertEqual(local_m["status"], "verified")
            self.assertEqual((batch_dir / "data.csv").read_bytes(), csv_bytes)
            self.assertFalse((batch_dir / "data.csv.part").exists())

            # 2. Re-downloading matching local file reuses safely (verified_reused)
            with NodeGatewayClient(settings, transport=httpx.MockTransport(flaky_handler)) as client:
                reused_m, _ = download_batch(client, settings, dataset="telecom", batch_id=VALID_BATCH_UUID)
            self.assertEqual(reused_m["status"], "verified_reused")

            # 3. Local file conflict (tampered local data.csv) refuses silent overwrite -> LOCAL_FILE_CONFLICT
            (batch_dir / "data.csv").write_bytes(b"corrupted local content")
            with NodeGatewayClient(settings, transport=httpx.MockTransport(flaky_handler)) as client:
                with self.assertRaises(BatchDownloadError) as ctx_conf:
                    download_batch(client, settings, dataset="telecom", batch_id=VALID_BATCH_UUID)
                self.assertEqual(ctx_conf.exception.error_code, "LOCAL_FILE_CONFLICT")
            self.assertEqual((batch_dir / "data.csv").read_bytes(), b"corrupted local content")

            # 4. Size mismatch & Checksum mismatch on fresh batch
            fresh_id = "11111111-1111-4111-8111-111111111111"
            manifest_fresh = _remote_manifest(csv_bytes, dataset="telecom", batch_id=fresh_id)

            def size_mismatch_handler(req: httpx.Request) -> httpx.Response:
                if req.url.path.endswith(fresh_id):
                    return httpx.Response(200, json=manifest_fresh)
                return httpx.Response(200, content=csv_bytes[:-5], headers={"X-Content-SHA256": valid_sha})

            with NodeGatewayClient(settings, transport=httpx.MockTransport(size_mismatch_handler)) as client:
                with self.assertRaises(BatchDownloadError) as ctx_sz:
                    download_batch(client, settings, dataset="telecom", batch_id=fresh_id)
                self.assertEqual(ctx_sz.exception.error_code, "SIZE_MISMATCH")

            def sha_mismatch_handler(req: httpx.Request) -> httpx.Response:
                if req.url.path.endswith(fresh_id):
                    return httpx.Response(200, json=manifest_fresh)
                # Same length, altered content -> CHECKSUM_MISMATCH
                altered = b"X" + csv_bytes[1:]
                return httpx.Response(200, content=altered, headers={"X-Content-SHA256": valid_sha})

            with NodeGatewayClient(settings, transport=httpx.MockTransport(sha_mismatch_handler)) as client:
                with self.assertRaises(BatchDownloadError) as ctx_sha:
                    download_batch(client, settings, dataset="telecom", batch_id=fresh_id)
                self.assertEqual(ctx_sha.exception.error_code, "CHECKSUM_MISMATCH")
            # Failed downloads never leave finalized data.csv or .part behind
            fresh_dir = tmp_dir / "telecom" / fresh_id
            self.assertFalse((fresh_dir / "data.csv").exists())
            self.assertFalse((fresh_dir / "data.csv.part").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
