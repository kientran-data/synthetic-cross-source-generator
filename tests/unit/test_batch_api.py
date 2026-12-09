"""Unit tests for Batch Delivery API (UT-005): dataset/UUID/manifest validation, pagination, storage errors, download headers."""

from __future__ import annotations

import asyncio
import io
import json
import pathlib
import sys
from typing import Any
import unittest
from urllib.parse import urlencode

from botocore.exceptions import BotoCoreError, ClientError, ReadTimeoutError

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from _service_loader import load_service_modules  # noqa: E402

_ba = load_service_modules("batch_api")
BatchApiSettings = _ba["config"].BatchApiSettings
BatchManifest = _ba["schemas"].BatchManifest
BatchSummary = _ba["schemas"].BatchSummary
decode_continuation_token = _ba["schemas"].decode_continuation_token
encode_continuation_token = _ba["schemas"].encode_continuation_token
validate_manifest_for_dataset = _ba["schemas"].validate_manifest_for_dataset
BatchMetadataInconsistentError = _ba["storage"].BatchMetadataInconsistentError
BatchNotFoundError = _ba["storage"].BatchNotFoundError
BatchStorageClient = _ba["storage"].BatchStorageClient
StorageTimeoutError = _ba["storage"].StorageTimeoutError
StorageUnavailableError = _ba["storage"].StorageUnavailableError
create_app = _ba["main"].create_app

BATCH_TOKEN = "BatchAPI_Static_Bearer_Token_UnitTest_0123456789abcd"
VALID_UUID = "be0850ff-f2b6-4aa1-a41a-46fc33a7e9f2"
VALID_SHA256 = "067cb36ea38355f8e2ffcbfc2dddcd47fccb95aa19e37b8bbc884e7d865b8bba"


def _batch_env(**overrides: str) -> dict[str, str]:
    base = {
        "S3_ENDPOINT_URL": "http://object-storage:9000",
        "S3_REGION": "us-east-1",
        "S3_ADDRESSING_STYLE": "path",
        "S3_READER_ACCESS_KEY": "batch_reader_test",
        "S3_READER_SECRET_KEY": "BatchReaderSecretPassword_12345!",
        "BATCH_API_BEARER_TOKEN": BATCH_TOKEN,
        "S3_TELECOM_BUCKET": "telecom-batches",
        "S3_VEHICLE_BUCKET": "vehicle-batches",
        "LOG_LEVEL": "WARNING",
    }
    base.update(overrides)
    return base


def _sample_manifest_dict(
    *,
    dataset: str = "vehicle",
    batch_id: str = VALID_UUID,
    size_bytes: int = 24,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "batch_id": batch_id,
        "dataset": dataset,
        "filename": "src_telecom_customers.csv" if dataset == "telecom" else "src_vehicle_registrations.csv",
        "format": "csv",
        "content_type": "text/csv",
        "size_bytes": size_bytes,
        "row_count": 2,
        "column_count": 32 if dataset == "telecom" else 28,
        "sha256": VALID_SHA256,
        "created_at": "2026-12-09T08:45:41Z",
    }


async def _asgi_get(
    app: Any,
    path: str,
    *,
    query_string: str = "",
    headers: list[tuple[str, str]] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    status_code = 0
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []
    sent = False
    response_done = asyncio.Event()

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await response_done.wait()
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        nonlocal status_code
        if msg["type"] == "http.response.start":
            status_code = int(msg["status"])
            for k, v in msg.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif msg["type"] == "http.response.body":
            chunks.append(msg.get("body", b""))
            if not msg.get("more_body", False):
                response_done.set()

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
        "server": ("127.0.0.1", 8006),
    }
    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks)


class FakeStreamingBody:
    """S3 StreamingBody double verifying chunk iteration and guaranteed close()."""

    def __init__(self, payload: bytes) -> None:
        self._buf = io.BytesIO(payload)
        self.closed = False

    def read(self, amt: int | None = None) -> bytes:
        return self._buf.read(amt)

    def iter_chunks(self, chunk_size: int = 1024):
        while True:
            chunk = self._buf.read(chunk_size)
            if not chunk:
                break
            yield chunk

    def close(self) -> None:
        self.closed = True


class FakeBotoS3Client:
    """In-memory boto3 S3 double for BatchStorageClient unit testing."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.list_pages: dict[tuple[str, str | None], dict[str, Any]] = {}
        self.fail_on: dict[str, Exception] = {}
        self.closed = False

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        if "list" in self.fail_on:
            raise self.fail_on["list"]
        bucket = kwargs["Bucket"]
        token = kwargs.get("ContinuationToken")
        if (bucket, token) in self.list_pages:
            return self.list_pages[(bucket, token)]
        prefix = kwargs.get("Prefix", "")
        keys = [{"Key": k} for (b, k) in sorted(self.objects) if b == bucket and k.startswith(prefix)]
        return {"Contents": keys[: kwargs.get("MaxKeys", 50)], "IsTruncated": False}

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        if "get" in self.fail_on:
            raise self.fail_on["get"]
        key_pair = (kwargs["Bucket"], kwargs["Key"])
        if key_pair not in self.objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "Not Found"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                "GetObject",
            )
        raw = self.objects[key_pair]
        return {"Body": FakeStreamingBody(raw), "ContentLength": len(raw)}

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        if "head" in self.fail_on:
            raise self.fail_on["head"]
        key_pair = (kwargs["Bucket"], kwargs["Key"])
        if key_pair not in self.objects:
            raise ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                "HeadObject",
            )
        return {"ContentLength": len(self.objects[key_pair])}

    def close(self) -> None:
        self.closed = True


class FakeStorageBackend:
    """Storage double injected into Batch API FastAPI app for route-level unit tests."""

    def __init__(self) -> None:
        self.opened = False
        self.closed = False
        self.readiness = {"telecom": "ready", "vehicle": "ready"}
        self.list_calls: list[tuple[str, int, str | None]] = []
        self.list_result: tuple[list[Any], bool, str | None] = ([], False, None)
        self.metadata_result: Any = BatchManifest.model_validate(_sample_manifest_dict())
        self.download_payload: bytes = b"plate_number,plate_color\n"
        self.last_body: FakeStreamingBody | None = None
        self.error_to_raise: Exception | None = None

    def open(self) -> None:
        self.opened = True

    def close(self) -> None:
        self.closed = True

    def check_readiness(self) -> dict[str, str]:
        return dict(self.readiness)

    def list_batches(self, dataset: str, *, page_size: int, s3_continuation_token: str | None):
        self.list_calls.append((dataset, page_size, s3_continuation_token))
        if self.error_to_raise:
            raise self.error_to_raise
        return self.list_result

    def get_batch_metadata(self, dataset: str, batch_id: str):
        if self.error_to_raise:
            raise self.error_to_raise
        return self.metadata_result

    def open_batch_download(self, dataset: str, batch_id: str):
        if self.error_to_raise:
            raise self.error_to_raise
        self.last_body = FakeStreamingBody(self.download_payload)
        manifest = BatchManifest.model_validate(
            _sample_manifest_dict(dataset=dataset, batch_id=batch_id, size_bytes=len(self.download_payload))
        )
        return manifest, self.last_body


class TestBatchApiConfigAndSchemas(unittest.TestCase):
    def test_settings_validation_and_secret_masking(self) -> None:
        cfg = BatchApiSettings.from_env(_batch_env())
        self.assertEqual(cfg.bucket_for("telecom"), "telecom-batches")
        self.assertEqual(cfg.bucket_for("vehicle"), "vehicle-batches")
        for text in (repr(cfg), str(cfg), str(cfg.safe_summary())):
            self.assertNotIn("BatchReaderSecretPassword_12345!", text)
            self.assertNotIn(BATCH_TOKEN, text)

        with self.assertRaises(ValueError):
            BatchApiSettings.from_env(_batch_env(S3_TELECOM_BUCKET="same-bucket", S3_VEHICLE_BUCKET="same-bucket"))
        with self.assertRaises(ValueError):
            BatchApiSettings.from_env(_batch_env(BATCH_API_BEARER_TOKEN="short"))
        with self.assertRaises(ValueError):
            cfg.bucket_for("bhxh")

    def test_manifest_validation_enforces_contract_strictly(self) -> None:
        valid = validate_manifest_for_dataset(
            _sample_manifest_dict(dataset="vehicle", batch_id=VALID_UUID),
            expected_dataset="vehicle",
            expected_batch_id=VALID_UUID,
        )
        self.assertEqual(valid.column_count, 28)

        # Dataset mismatch, batch_id mismatch, wrong filename, wrong column_count, extra field, bad sha256
        bad_mutations = [
            {"dataset": "telecom"},
            {"batch_id": "11111111-1111-4111-8111-111111111111"},
            {"filename": "wrong.csv"},
            {"column_count": 99},
            {"sha256": "not-a-sha256"},
            {"extra_secret": "forbidden"},
        ]
        for mutation in bad_mutations:
            raw = {**_sample_manifest_dict(dataset="vehicle", batch_id=VALID_UUID), **mutation}
            with self.assertRaises(ValueError):
                validate_manifest_for_dataset(raw, expected_dataset="vehicle", expected_batch_id=VALID_UUID)

    def test_continuation_token_dataset_binding(self) -> None:
        tok = encode_continuation_token("telecom", "s3-opaque-cursor-1")
        self.assertEqual(decode_continuation_token("telecom", tok), "s3-opaque-cursor-1")
        # Cross-dataset token rejected with HTTPException 422
        with self.assertRaises(Exception) as ctx:
            decode_continuation_token("vehicle", tok)
        self.assertEqual(getattr(ctx.exception, "status_code", None), 422)

        for bad_tok in ("", "!!!not-base64!!!", "A" * 3000):
            with self.assertRaises(Exception) as ctx:
                decode_continuation_token("telecom", bad_tok)
            self.assertEqual(getattr(ctx.exception, "status_code", None), 422)


class TestBatchApiRoutesAndStorage(unittest.TestCase):
    def test_auth_dataset_uuid_pagination_and_error_mapping(self) -> None:
        async def scenario() -> None:
            cfg = BatchApiSettings.from_env(_batch_env())
            storage = FakeStorageBackend()
            summary = BatchSummary(
                batch_id=VALID_UUID,
                filename="src_telecom_customers.csv",
                format="csv",
                size_bytes=24,
                row_count=2,
                column_count=32,
                sha256=VALID_SHA256,
                created_at="2026-12-09T08:45:41Z",
            )
            next_tok = encode_continuation_token("telecom", "cursor-page-2")
            storage.list_result = ([summary], True, next_tok)

            app = create_app(settings=cfg, storage=storage)
            auth = [("Authorization", f"Bearer {BATCH_TOKEN}")]

            async with app.router.lifespan_context(app):
                # /live and /health
                st_l, _, raw_l = await _asgi_get(app, "/live")
                self.assertEqual(st_l, 200)
                self.assertEqual(json.loads(raw_l), {"status": "ok", "service": "batch-api"})

                st_h, _, raw_h = await _asgi_get(app, "/health")
                self.assertEqual(st_h, 200)
                self.assertEqual(json.loads(raw_h)["storage"], "connected")

                # Unauthorized checks
                for bad_hdrs in (
                    [],
                    [("Authorization", "Bearer wrong-token")],
                    [("Authorization", f"Bearer {BATCH_TOKEN}"), ("Authorization", f"Bearer {BATCH_TOKEN}")],
                ):
                    st_u, rh_u, raw_u = await _asgi_get(app, "/api/v1/batches/telecom", headers=bad_hdrs)
                    self.assertEqual(st_u, 401)
                    self.assertEqual(rh_u.get("www-authenticate"), "Bearer")
                    self.assertEqual(json.loads(raw_u)["detail"]["code"], "UNAUTHORIZED")

                # Valid paginated list with continuation token
                st_list, _, raw_list = await _asgi_get(
                    app,
                    "/api/v1/batches/telecom",
                    query_string=urlencode({"page_size": "25", "continuation_token": next_tok}),
                    headers=auth,
                )
                self.assertEqual(st_list, 200)
                body_list = json.loads(raw_list)
                self.assertEqual(body_list["dataset"], "telecom")
                self.assertEqual(body_list["count"], 1)
                self.assertTrue(body_list["has_next"])
                self.assertEqual(storage.list_calls[-1], ("telecom", 25, "cursor-page-2"))

                # Invalid dataset, invalid UUID, bad page_size, cross-dataset cursor, extra query params -> 422
                for path, qs in (
                    ("/api/v1/batches/bhxh", ""),
                    ("/api/v1/batches/telecom/NOT-A-UUID", ""),
                    (f"/api/v1/batches/telecom/{VALID_UUID.upper()}", ""),
                    ("/api/v1/batches/telecom", "page_size=0"),
                    ("/api/v1/batches/telecom", "page_size=101"),
                    ("/api/v1/batches/telecom", "unknown=1"),
                    ("/api/v1/batches/vehicle", urlencode({"continuation_token": next_tok})),
                    (f"/api/v1/batches/vehicle/{VALID_UUID}", "extra=1"),
                ):
                    st_v, _, raw_v = await _asgi_get(app, path, query_string=qs, headers=auth)
                    self.assertEqual(st_v, 422, f"path={path} qs={qs} got {st_v}")
                    self.assertEqual(json.loads(raw_v)["detail"]["code"], "VALIDATION_ERROR")

                # Storage exception mapping
                for exc, exp_st, exp_code in (
                    (BatchNotFoundError("missing"), 404, "BATCH_NOT_FOUND"),
                    (BatchMetadataInconsistentError("corrupt"), 503, "BATCH_METADATA_INCONSISTENT"),
                    (StorageTimeoutError("slow"), 503, "STORAGE_TIMEOUT"),
                    (StorageUnavailableError("down"), 503, "STORAGE_UNAVAILABLE"),
                    (RuntimeError("unexpected"), 500, "INTERNAL_ERROR"),
                ):
                    storage.error_to_raise = exc
                    st_e, _, raw_e = await _asgi_get(
                        app, f"/api/v1/batches/vehicle/{VALID_UUID}", headers=auth
                    )
                    self.assertEqual(st_e, exp_st)
                    self.assertEqual(json.loads(raw_e)["detail"]["code"], exp_code)

        asyncio.run(scenario())

    def test_download_response_headers_and_stream_body_close(self) -> None:
        async def scenario() -> None:
            cfg = BatchApiSettings.from_env(_batch_env())
            storage = FakeStorageBackend()
            storage.download_payload = b"plate_number,plate_color\n30A12345,White\n"
            app = create_app(settings=cfg, storage=storage)
            auth = [("Authorization", f"Bearer {BATCH_TOKEN}")]

            async with app.router.lifespan_context(app):
                st, rh, raw = await _asgi_get(
                    app, f"/api/v1/batches/vehicle/{VALID_UUID}/download", headers=auth
                )
                self.assertEqual(st, 200)
                self.assertEqual(raw, storage.download_payload)
                self.assertIn("text/csv", rh.get("content-type", ""))
                self.assertEqual(
                    rh.get("content-disposition"),
                    'attachment; filename="src_vehicle_registrations.csv"',
                )
                self.assertEqual(rh.get("content-length"), str(len(storage.download_payload)))
                self.assertEqual(rh.get("x-content-sha256"), VALID_SHA256)
                self.assertEqual(rh.get("cache-control"), "no-store")
                self.assertEqual(rh.get("content-encoding"), "identity")
                self.assertIsNotNone(storage.last_body)
                self.assertTrue(storage.last_body.closed)

        asyncio.run(scenario())

    def test_storage_client_manifest_consistency_and_boto_error_translation(self) -> None:
        cfg = BatchApiSettings.from_env(_batch_env())
        sc = BatchStorageClient(cfg)
        fake_s3 = FakeBotoS3Client()
        sc._client = fake_s3

        csv_raw = b"a,b\n1,2\n"
        manifest_raw = json.dumps(_sample_manifest_dict(dataset="vehicle", batch_id=VALID_UUID, size_bytes=len(csv_raw))).encode("utf-8")
        fake_s3.objects[("vehicle-batches", f"manifests/{VALID_UUID}.json")] = manifest_raw
        fake_s3.objects[("vehicle-batches", f"batches/{VALID_UUID}/data.csv")] = csv_raw

        # Valid metadata & download
        meta = sc.get_batch_metadata("vehicle", VALID_UUID)
        self.assertEqual(meta.size_bytes, len(csv_raw))
        dl_meta, body = sc.open_batch_download("vehicle", VALID_UUID)
        self.assertEqual(dl_meta.batch_id, VALID_UUID)
        body.close()

        # Missing batch -> BatchNotFoundError
        with self.assertRaises(BatchNotFoundError):
            sc.get_batch_metadata("vehicle", "00000000-0000-4000-8000-000000000000")

        # Size mismatch between manifest and stored CSV -> BatchMetadataInconsistentError
        fake_s3.objects[("vehicle-batches", f"batches/{VALID_UUID}/data.csv")] = b"short"
        with self.assertRaises(BatchMetadataInconsistentError):
            sc.get_batch_metadata("vehicle", VALID_UUID)
        with self.assertRaises(BatchMetadataInconsistentError):
            sc.open_batch_download("vehicle", VALID_UUID)

        # Missing CSV object while manifest exists -> BatchMetadataInconsistentError
        del fake_s3.objects[("vehicle-batches", f"batches/{VALID_UUID}/data.csv")]
        with self.assertRaises(BatchMetadataInconsistentError):
            sc.get_batch_metadata("vehicle", VALID_UUID)

        # Timeout & BotoCoreError translation
        fake_s3.fail_on["get"] = ReadTimeoutError(endpoint_url="http://object-storage:9000")
        with self.assertRaises(StorageTimeoutError):
            sc.get_batch_metadata("vehicle", VALID_UUID)

        fake_s3.fail_on["get"] = BotoCoreError()
        with self.assertRaises(StorageUnavailableError):
            sc.get_batch_metadata("vehicle", VALID_UUID)

        # Readiness checks handle bucket failures gracefully
        fake_s3.fail_on["list"] = BotoCoreError()
        self.assertEqual(sc.check_readiness(), {"telecom": "unavailable", "vehicle": "unavailable"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
