"""Unit tests for NODE Gateway (UT-004): auth, routing, token substitution, error/timeout mapping, streaming."""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
from typing import Any
import unittest
from urllib.parse import urlencode

import httpx

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from _service_loader import load_service_modules  # noqa: E402

_gw = load_service_modules("node_gateway")
GatewaySettings = _gw["config"].GatewaySettings
UpstreamGatewayClient = _gw["upstream"].UpstreamGatewayClient
create_app = _gw["main"].create_app

EXT_TOKEN = "EXT_Gateway_Bearer_Token_UnitTest_0123456789abcdef"
BHXH_TOKEN = "INT_BHXH_Bearer_Token_UnitTest_0123456789abcdef01"
CAM_TOKEN = "INT_Camera_Bearer_Token_UnitTest_0123456789abcdef"
BATCH_TOKEN = "INT_Batch_Bearer_Token_UnitTest_0123456789abcdef0"
VALID_UUID = "e85330ce-a987-4e11-8ef7-25a30e0dc2ec"
VALID_SHA256 = "a" * 64


def _gateway_env(**overrides: str) -> dict[str, str]:
    base = {
        "NODE_GATEWAY_BEARER_TOKEN": EXT_TOKEN,
        "BHXH_API_BEARER_TOKEN": BHXH_TOKEN,
        "CAMERA_QUERY_V2_BEARER_TOKEN": CAM_TOKEN,
        "BATCH_API_BEARER_TOKEN": BATCH_TOKEN,
        "NODE_BATCH_ENABLED": "true",
        "NODE_BHXH_BASE_URL": "http://bhxh-query-api:8005",
        "NODE_CAMERA_BASE_URL": "http://camera-query-api:8002",
        "NODE_BATCH_BASE_URL": "http://batch-api:8006",
        "NODE_UPSTREAM_CONNECT_TIMEOUT": "2",
        "NODE_UPSTREAM_READ_TIMEOUT": "5",
        "NODE_UPSTREAM_TOTAL_DEADLINE": "8",
        "NODE_BATCH_READ_TIMEOUT": "10",
        "NODE_BATCH_TOTAL_TIMEOUT": "30",
        "LOG_LEVEL": "WARNING",
    }
    base.update(overrides)
    return base


async def _asgi_request(
    app: Any,
    path: str,
    *,
    method: str = "GET",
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
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string.encode("utf-8"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 0),
        "server": ("127.0.0.1", 8000),
    }
    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks)


def _paginated_body(rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    data = rows if rows is not None else [{"id": "1"}]
    return {
        "page": 1,
        "page_size": 50,
        "count": len(data),
        "total_records": len(data),
        "total_pages": 1 if data else 0,
        "has_next": False,
        "data": data,
    }


def _manifest_body(dataset: str = "telecom", batch_id: str = VALID_UUID) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "batch_id": batch_id,
        "dataset": dataset,
        "filename": "src_telecom_customers.csv" if dataset == "telecom" else "src_vehicle_registrations.csv",
        "format": "csv",
        "content_type": "text/csv",
        "size_bytes": 128,
        "row_count": 2,
        "column_count": 32 if dataset == "telecom" else 28,
        "sha256": VALID_SHA256,
        "created_at": "2026-12-09T08:00:00Z",
    }


class _AsyncBytesStream(httpx.AsyncByteStream):
    """Unconsumed async byte stream compatible with httpx client.send(..., stream=True)."""

    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    async def __aiter__(self):
        yield self._payload


def _mock_upstream_client(
    settings: GatewaySettings,
    handler: Any,
    download_handler: Any | None = None,
) -> UpstreamGatewayClient:
    """Create a real UpstreamGatewayClient wired to in-memory httpx.MockTransport."""
    client = UpstreamGatewayClient(settings)
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    if settings.batch_enabled:
        client._download_client = httpx.AsyncClient(
            transport=httpx.MockTransport(download_handler or handler)
        )
        client._download_semaphore = asyncio.Semaphore(settings.batch_max_concurrent_downloads)
    return client


class TestNodeGatewayConfig(unittest.TestCase):
    def test_settings_validation_distinct_tokens_and_secret_masking(self) -> None:
        cfg = GatewaySettings.from_env(_gateway_env())
        self.assertTrue(cfg.batch_enabled)
        for text in (repr(cfg), str(cfg), str(cfg.safe_summary())):
            for secret in (EXT_TOKEN, BHXH_TOKEN, CAM_TOKEN, BATCH_TOKEN):
                self.assertNotIn(secret, text)

        # Duplicate token between external and internal backend must fail closed
        with self.assertRaises(ValueError):
            GatewaySettings.from_env(_gateway_env(BHXH_API_BEARER_TOKEN=EXT_TOKEN))

        # Short or non-ASCII token rejected
        for bad in ("too_short", "A" * 30 + "TiếngViệt", "A" * 30 + "!@#$"):
            with self.assertRaises(ValueError):
                GatewaySettings.from_env(_gateway_env(NODE_GATEWAY_BEARER_TOKEN=bad))

        # Deadline < read_timeout rejected
        with self.assertRaises(ValueError):
            GatewaySettings.from_env(
                _gateway_env(NODE_UPSTREAM_READ_TIMEOUT="10", NODE_UPSTREAM_TOTAL_DEADLINE="5")
            )

        # Invalid URL embedding credentials rejected
        with self.assertRaises(ValueError):
            GatewaySettings.from_env(_gateway_env(NODE_BHXH_BASE_URL="http://user:pass@bhxh-query-api:8005"))

        # TLS enabled without cert/key files fails closed
        with self.assertRaises(ValueError):
            GatewaySettings.from_env(_gateway_env(NODE_GATEWAY_TLS_ENABLED="true"))


class TestNodeGatewayAuthAndRouting(unittest.TestCase):
    def test_bearer_auth_missing_invalid_duplicate_and_query_creds(self) -> None:
        async def scenario() -> None:
            cfg = GatewaySettings.from_env(_gateway_env())
            seen_requests: list[httpx.Request] = []

            def handler(req: httpx.Request) -> httpx.Response:
                seen_requests.append(req)
                return httpx.Response(200, json=_paginated_body())

            upstream = _mock_upstream_client(cfg, handler)
            app = create_app(settings=cfg, upstream=upstream, batch_enabled=True)

            async with app.router.lifespan_context(app):
                # Case-insensitive Bearer scheme accepted
                for scheme in ("Bearer", "bearer", "BEARER"):
                    st, rh, raw = await _asgi_request(
                        app,
                        "/api/v1/bhxh",
                        query_string="from_date=2025-01-01",
                        headers=[("Authorization", f"{scheme} {EXT_TOKEN}")],
                    )
                    self.assertEqual(st, 200)
                    self.assertIn("x-request-id", rh)
                    self.assertEqual(json.loads(raw)["count"], 1)

                count_after_valid = len(seen_requests)

                # Missing, invalid, wrong-case token, internal token, malformed, duplicate headers -> 401
                bad_headers: list[list[tuple[str, str]]] = [
                    [],
                    [("Authorization", "Bearer wrong-token-value")],
                    [("Authorization", f"Bearer {EXT_TOKEN.swapcase()}")],
                    [("Authorization", f"Bearer {BHXH_TOKEN}")],
                    [("Authorization", f"Basic {EXT_TOKEN}")],
                    [("Authorization", f"Bearer  {EXT_TOKEN}")],
                    [("Authorization", "Bearer " + "A" * 30 + "é")],
                    [("Authorization", f"Bearer {EXT_TOKEN}"), ("Authorization", f"Bearer {EXT_TOKEN}")],
                ]
                for hdrs in bad_headers:
                    st, rh, raw = await _asgi_request(
                        app,
                        "/api/v1/bhxh",
                        query_string="from_date=2025-01-01",
                        headers=hdrs,
                    )
                    body = json.loads(raw)
                    self.assertEqual(st, 401, f"Expected 401 for {hdrs}")
                    self.assertEqual(rh.get("www-authenticate"), "Bearer")
                    self.assertEqual(body["detail"]["code"], "UNAUTHORIZED")
                    self.assertNotIn(EXT_TOKEN, raw.decode("utf-8"))

                # Query-string credential param rejected with 422 before hitting upstream
                st_q, _, raw_q = await _asgi_request(
                    app,
                    "/api/v1/bhxh",
                    query_string=urlencode({"from_date": "2025-01-01", "access_token": "leak"}),
                    headers=[("Authorization", f"Bearer {EXT_TOKEN}")],
                )
                self.assertEqual(st_q, 422)
                self.assertEqual(json.loads(raw_q)["detail"]["code"], "VALIDATION_ERROR")

                # None of the rejected requests reached upstream
                self.assertEqual(len(seen_requests), count_after_valid)

        asyncio.run(scenario())

    def test_backend_routing_and_internal_token_substitution(self) -> None:
        async def scenario() -> None:
            cfg = GatewaySettings.from_env(_gateway_env())
            captured: list[tuple[str, str, str]] = []

            def handler(req: httpx.Request) -> httpx.Response:
                auth_hdr = req.headers.get("authorization", "")
                captured.append((str(req.url.host), req.url.path, auth_hdr))
                if req.url.path == "/api/v1/bhxh":
                    return httpx.Response(200, json=_paginated_body([{"row": "bhxh"}]))
                if req.url.path == "/api/v2/camera/observations":
                    return httpx.Response(200, json=_paginated_body([{"row": "cam"}]))
                if req.url.path == f"/api/v1/batches/telecom/{VALID_UUID}":
                    return httpx.Response(200, json=_manifest_body("telecom", VALID_UUID))
                return httpx.Response(404, json={"detail": {"code": "NOT_FOUND", "message": "not found"}})

            upstream = _mock_upstream_client(cfg, handler)
            app = create_app(settings=cfg, upstream=upstream, batch_enabled=True)
            auth = [("Authorization", f"Bearer {EXT_TOKEN}")]

            async with app.router.lifespan_context(app):
                st1, _, _ = await _asgi_request(app, "/api/v1/bhxh", query_string="from_date=2025-01-01", headers=auth)
                st2, _, _ = await _asgi_request(
                    app, "/api/v1/camera/observations", query_string="camera_id=CAM_01", headers=auth
                )
                st3, _, _ = await _asgi_request(
                    app, f"/api/v1/batches/telecom/{VALID_UUID}", headers=auth
                )
                self.assertEqual((st1, st2, st3), (200, 200, 200))

            self.assertEqual(
                captured,
                [
                    ("bhxh-query-api", "/api/v1/bhxh", f"Bearer {BHXH_TOKEN}"),
                    ("camera-query-api", "/api/v2/camera/observations", f"Bearer {CAM_TOKEN}"),
                    ("batch-api", f"/api/v1/batches/telecom/{VALID_UUID}", f"Bearer {BATCH_TOKEN}"),
                ],
            )
            # External token never forwarded to any backend
            for _, _, auth_hdr in captured:
                self.assertNotIn(EXT_TOKEN, auth_hdr)

        asyncio.run(scenario())

    def test_batch_routes_hidden_when_feature_flag_disabled(self) -> None:
        async def scenario() -> None:
            cfg = GatewaySettings.from_env(_gateway_env(NODE_BATCH_ENABLED="false"))
            upstream = _mock_upstream_client(cfg, lambda _r: httpx.Response(200, json=_paginated_body()))
            app = create_app(settings=cfg, upstream=upstream, batch_enabled=False)
            auth = [("Authorization", f"Bearer {EXT_TOKEN}")]

            async with app.router.lifespan_context(app):
                st, _, raw = await _asgi_request(app, "/api/v1/batches/telecom", headers=auth)
                self.assertEqual(st, 404)
                self.assertEqual(json.loads(raw)["detail"]["code"], "ROUTE_NOT_FOUND")

        asyncio.run(scenario())


class TestNodeGatewayErrorTimeoutAndStreaming(unittest.TestCase):
    def test_upstream_error_mapping_and_timeout_handling(self) -> None:
        async def scenario() -> None:
            cfg = GatewaySettings.from_env(_gateway_env(NODE_UPSTREAM_MAX_RESPONSE_BYTES="65536"))
            mode: dict[str, str] = {"current": "400_backend"}

            def handler(req: httpx.Request) -> httpx.Response:
                m = mode["current"]
                if m == "400_backend":
                    return httpx.Response(
                        400, json={"detail": {"code": "FILTER_REQUIRED", "message": "At least one filter required"}}
                    )
                if m == "401_upstream":
                    return httpx.Response(
                        401, json={"detail": {"code": "UNAUTHORIZED", "message": "internal auth failed"}}
                    )
                if m == "non_json":
                    return httpx.Response(200, text="<html>bad gateway</html>", headers={"content-type": "text/html"})
                if m == "bad_schema":
                    return httpx.Response(200, json={"unexpected": "shape"})
                if m == "oversized":
                    return httpx.Response(
                        200,
                        json={"data": "x" * 70000},
                        headers={"content-type": "application/json", "content-length": "70050"},
                    )
                if m == "timeout":
                    raise httpx.ReadTimeout("simulated backend timeout")
                if m == "connect_err":
                    raise httpx.ConnectError("simulated refused connection")
                raise httpx.HTTPError("generic transport error")

            upstream = _mock_upstream_client(cfg, handler)
            app = create_app(settings=cfg, upstream=upstream, batch_enabled=True)
            auth = [("Authorization", f"Bearer {EXT_TOKEN}")]

            expected_cases = [
                ("400_backend", 400, "FILTER_REQUIRED"),
                ("401_upstream", 502, "UPSTREAM_AUTH_ERROR"),
                ("non_json", 502, "UPSTREAM_ERROR"),
                ("bad_schema", 502, "UPSTREAM_ERROR"),
                ("oversized", 502, "UPSTREAM_ERROR"),
                ("timeout", 504, "UPSTREAM_TIMEOUT"),
                ("connect_err", 503, "UPSTREAM_UNAVAILABLE"),
                ("generic_http", 502, "UPSTREAM_ERROR"),
            ]
            async with app.router.lifespan_context(app):
                for key, exp_status, exp_code in expected_cases:
                    mode["current"] = key
                    st, _, raw = await _asgi_request(
                        app, "/api/v1/bhxh", query_string="from_date=2025-01-01", headers=auth
                    )
                    body = json.loads(raw)
                    self.assertEqual(st, exp_status, f"mode={key} got {st}: {body}")
                    self.assertEqual(body["detail"]["code"], exp_code)

        asyncio.run(scenario())

    def test_streaming_batch_download_headers_timeout_and_health(self) -> None:
        async def scenario() -> None:
            cfg = GatewaySettings.from_env(_gateway_env())
            csv_bytes = b"col1,col2\n1,2\n"
            dl_mode: dict[str, str] = {"current": "ok"}

            def json_handler(req: httpx.Request) -> httpx.Response:
                if req.url.path == "/health" and req.url.host == "bhxh-query-api":
                    return httpx.Response(200, json={"status": "ok", "schema": "ready"})
                if req.url.path == "/api/v2/camera/health":
                    return httpx.Response(200, json={"status": "ok", "schema": "ready"})
                if req.url.path == "/health" and req.url.host == "batch-api":
                    if dl_mode["current"] == "degraded":
                        return httpx.Response(503, json={"status": "unavailable"})
                    return httpx.Response(
                        200,
                        json={
                            "status": "ok",
                            "storage": "connected",
                            "buckets": {"telecom": "ready", "vehicle": "ready"},
                        },
                    )
                return httpx.Response(404, json={"detail": {"code": "NOT_FOUND", "message": "not found"}})

            def dl_handler(req: httpx.Request) -> httpx.Response:
                self.assertEqual(req.headers.get("authorization"), f"Bearer {BATCH_TOKEN}")
                m = dl_mode["current"]
                if m == "ok":
                    return httpx.Response(
                        200,
                        stream=_AsyncBytesStream(csv_bytes),
                        headers={
                            "Content-Type": "text/csv; charset=utf-8",
                            "Content-Disposition": 'attachment; filename="src_telecom_customers.csv"',
                            "Content-Length": str(len(csv_bytes)),
                            "X-Content-SHA256": VALID_SHA256,
                            "Cache-Control": "no-store",
                            "Content-Encoding": "identity",
                        },
                    )
                if m == "bad_headers":
                    return httpx.Response(
                        200,
                        content=csv_bytes,
                        headers={"Content-Type": "text/csv", "Content-Disposition": 'attachment; filename="evil.exe"'},
                    )
                if m == "not_found":
                    return httpx.Response(
                        404, json={"detail": {"code": "BATCH_NOT_FOUND", "message": "Requested batch was not found"}}
                    )
                raise httpx.ReadTimeout("simulated download timeout")

            upstream = _mock_upstream_client(cfg, json_handler, dl_handler)
            app = create_app(settings=cfg, upstream=upstream, batch_enabled=True)
            auth = [("Authorization", f"Bearer {EXT_TOKEN}")]

            async with app.router.lifespan_context(app):
                # /live and /health ready
                st_live, _, raw_live = await _asgi_request(app, "/live")
                self.assertEqual(st_live, 200)
                self.assertEqual(json.loads(raw_live), {"status": "ok", "service": "node-gateway"})

                st_h, _, raw_h = await _asgi_request(app, "/health")
                self.assertEqual(st_h, 200)
                self.assertEqual(
                    json.loads(raw_h),
                    {"status": "ok", "services": {"bhxh": "ready", "camera": "ready", "batch": "ready"}},
                )

                # Valid streaming download
                st_dl, rh_dl, raw_dl = await _asgi_request(
                    app, f"/api/v1/batches/telecom/{VALID_UUID}/download", headers=auth
                )
                self.assertEqual(st_dl, 200)
                self.assertEqual(raw_dl, csv_bytes)
                self.assertEqual(rh_dl.get("x-content-sha256"), VALID_SHA256)
                self.assertEqual(rh_dl.get("content-length"), str(len(csv_bytes)))

                # Unsafe filename header rejected -> 502
                dl_mode["current"] = "bad_headers"
                st_bad, _, raw_bad = await _asgi_request(
                    app, f"/api/v1/batches/telecom/{VALID_UUID}/download", headers=auth
                )
                self.assertEqual(st_bad, 502)
                self.assertEqual(json.loads(raw_bad)["detail"]["code"], "UPSTREAM_ERROR")

                # Missing batch -> 404 pass-through
                dl_mode["current"] = "not_found"
                st_404, _, raw_404 = await _asgi_request(
                    app, f"/api/v1/batches/telecom/{VALID_UUID}/download", headers=auth
                )
                self.assertEqual(st_404, 404)
                self.assertEqual(json.loads(raw_404)["detail"]["code"], "BATCH_NOT_FOUND")

                # Download timeout -> 504
                dl_mode["current"] = "timeout"
                st_504, _, raw_504 = await _asgi_request(
                    app, f"/api/v1/batches/telecom/{VALID_UUID}/download", headers=auth
                )
                self.assertEqual(st_504, 504)
                self.assertEqual(json.loads(raw_504)["detail"]["code"], "UPSTREAM_TIMEOUT")

                # Degraded /health -> 503
                dl_mode["current"] = "degraded"
                st_deg, _, raw_deg = await _asgi_request(app, "/health")
                self.assertEqual(st_deg, 503)
                self.assertEqual(json.loads(raw_deg)["status"], "degraded")

                # Semaphore fully released after all outcomes
                self.assertEqual(upstream._download_semaphore._value, cfg.batch_max_concurrent_downloads)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main(verbosity=2)
