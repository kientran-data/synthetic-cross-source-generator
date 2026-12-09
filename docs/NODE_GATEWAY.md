---
title: NODE Gateway Architecture & API Specification
status: current
last_verified: 2026-12-09
scope: STEP-08 (Central Authenticated HTTP Access Gateway)
---

# NODE Gateway (`services/node_gateway/`)

Central asynchronous FastAPI HTTP gateway serving as the **sole external access point** for the `OUT` consumer to query synthetic Vietnamese **BHXH** and **AI Camera** datasets without direct network access to backend microservices, PostgreSQL, or internal credentials.

> [!IMPORTANT]
> - `NODE` denotes the central access gateway node in the delivery architecture (implemented in Python 3.13 + FastAPI + HTTPX, not Node.js).
> - **Status:** Implementation complete (`STEP-08`); comprehensive runtime, security, and load verification are deferred to **STEP-14**. Not production-ready.
> - **Batch delivery integrated (`STEP-11`):** Public routes `GET /api/v1/batches/{dataset}`, `GET /api/v1/batches/{dataset}/{batch_id}`, and dedicated raw-byte streaming `GET /api/v1/batches/{dataset}/{batch_id}/download` are mounted when `NODE_BATCH_ENABLED=true` (see [`docs/BATCH_DELIVERY_API.md`](BATCH_DELIVERY_API.md)). Query-only deployments remain supported when `NODE_BATCH_ENABLED=false`.

---

## 1. Architecture & Request Flow

```mermaid
flowchart LR
    OUT["External Consumer (OUT)"] -->|"GET /api/v1/bhxh or /api/v1/camera/observations\nAuthorization: Bearer <NODE_GATEWAY_BEARER_TOKEN>"| GW["node-gateway (:8000, host 127.0.0.1:8088)\n1. Verify external Bearer token\n2. Validate param allowlist & uniqueness\n3. Replace Authorization with backend token\n4. Forward via shared HTTPX AsyncClient"]
    GW -->|"GET /api/v1/bhxh\nAuthorization: Bearer <BHXH_API_BEARER_TOKEN>"| BHXH["bhxh-query-api (:8005, private)"]
    GW -->|"GET /api/v2/camera/observations\nAuthorization: Bearer <CAMERA_QUERY_V2_BEARER_TOKEN>"| CAM["camera-query-api (:8002, private)"]
```

- **Runtime stack:** Python `3.13-slim`, `fastapi==0.115.12`, `uvicorn==0.34.0` (`--workers 1 --no-access-log`), `httpx==0.28.1`, non-root user `appuser` (UID `10001`), internal port `8000`.
- **Zero database access:** Contains no PostgreSQL driver (`psycopg`), no SQL, no database credentials, and no local persistent storage.
- **Module layout ([`services/node_gateway/`](../services/node_gateway/)):**
  - `config.py` — Immutable `GatewaySettings`, 3-token distinctness validation, secret masking, fixed upstream URL validation, optional fail-closed TLS file check.
  - `auth.py` — External fail-closed Bearer Token gate (`hmac.compare_digest()`, RFC 6750 ASCII, rejects duplicate headers/`X-API-Key`).
  - `schemas.py` — Raw `multi_items()` query-parameter allowlist/uniqueness/credential rejection, `X-Request-ID` validation, response envelope & Ground Truth leak guard.
  - `upstream.py` — Single shared `httpx.AsyncClient` (`follow_redirects=False`, `trust_env=False`, `verify=True`), streaming response cap (`10 MiB`), overall `asyncio.timeout` deadline, internal token injection, concurrent readiness probes.
  - `main.py` — Application factory (`create_app()`), lifespan client lifecycle, sanitized `X-Request-ID` logging middleware, standardized error handlers, `/live`, `/health`, and `/api/v1/*` query router.

---

## 2. Public-to-Internal Endpoint Mapping

| Public Gateway Endpoint | Auth | Internal Target | Allowed Query Parameters |
|---|---|---|---|
| `GET /live` | None | Gateway process only (no upstream call) | None |
| `GET /health` | None | Concurrent `GET /health` (BHXH) + `GET /api/v2/camera/health` (Camera v2) | None |
| `GET /api/v1/bhxh` | External Bearer | `http://bhxh-query-api:8005/api/v1/bhxh` | `from_date`, `to_date`, `province`, `page`, `page_size` |
| `GET /api/v1/camera/observations` | External Bearer | `http://camera-query-api:8002/api/v2/camera/observations` | `camera_id`, `road_name`, `observed_at_from`, `observed_at_to`, `page`, `page_size` |
| `GET /api/v1/batches/{dataset}` | External Bearer | `http://batch-api:8006/api/v1/batches/{dataset}` *(when `NODE_BATCH_ENABLED=true`)* | `page_size`, `continuation_token` |
| `GET /api/v1/batches/{dataset}/{batch_id}` | External Bearer | `http://batch-api:8006/api/v1/batches/{dataset}/{batch_id}` | None |
| `GET /api/v1/batches/{dataset}/{batch_id}/download` | External Bearer | `http://batch-api:8006/api/v1/batches/{dataset}/{batch_id}/download` *(streaming)* | None |

- **Not exposed through Gateway:** Legacy Camera v1 (`/api/v1/camera/observations` on backend), `camera-publisher`, `camera-webhook-api`, `vehicle-api`, and `/docs`/`/redoc`/`/openapi.json` (disabled by default via `NODE_GATEWAY_ENABLE_DOCS=false`).
- **No catch-all proxy:** Any other path returns `404 ROUTE_NOT_FOUND`; unsupported HTTP methods return `405 METHOD_NOT_ALLOWED`.

---

## 3. Authentication & Token Injection

1. **External verification (`auth.py`):**
   - Validates `Authorization: Bearer <NODE_GATEWAY_BEARER_TOKEN>` before any upstream traffic.
   - Case-insensitive `Bearer` scheme, case-sensitive `hmac.compare_digest()`, RFC 6750 ASCII syntax, min length `32`, single `Authorization` header only.
   - Rejects `X-API-Key`, query-string credentials, and duplicate/malformed headers with `HTTP 401 UNAUTHORIZED` + `WWW-Authenticate: Bearer`.
2. **Credential separation (`config.py`):**
   - Startup fails closed unless `NODE_GATEWAY_BEARER_TOKEN`, `BHXH_API_BEARER_TOKEN`, and `CAMERA_QUERY_V2_BEARER_TOKEN` are **all distinct** `>= 32`-char ASCII tokens.
3. **Internal injection (`upstream.py`):**
   - Never forwards client `Authorization`, `Cookie`, or arbitrary headers.
   - Constructs a fresh upstream header dictionary with `Authorization: Bearer <INTERNAL_BACKEND_TOKEN>`, `Accept: application/json`, and `X-Request-ID`.

---

## 4. Query Parameter & Response Forwarding

- Inspects raw `request.query_params.multi_items()` prior to dict conversion so duplicate keys are never collapsed silently.
- Rejects credential-like parameter names (`token`, `api_key`, `password`, etc.), unknown keys, duplicate keys, control characters, and values `> 1024` chars with `HTTP 422 VALIDATION_ERROR`.
- Preserves Unicode Vietnamese strings (`road_name`, `province`), timezone offsets, and `+` characters via HTTPX `params=` encoding.
- Validates backend `200` JSON responses conform to the exact 7-field paginated contract (`page`, `page_size`, `count == len(data)`, `total_records`, `total_pages`, `has_next`, `data`) with zero forbidden Ground Truth keys, without adding any extra wrapper or secondary pagination.
- Enforces bounded streaming (`NODE_UPSTREAM_MAX_RESPONSE_BYTES`, default `10 MiB`) and disables redirect following (`follow_redirects=False`).

---

## 5. Upstream Timeouts & Standardized Error Codes

| Configuration Variable | Default | Purpose |
|---|---|---|
| `NODE_UPSTREAM_CONNECT_TIMEOUT` | `3` s | TCP connect timeout to internal API |
| `NODE_UPSTREAM_READ_TIMEOUT` | `10` s | Read timeout (aligned above backend `5s` `statement_timeout`) |
| `NODE_UPSTREAM_WRITE_TIMEOUT` | `5` s | Request write timeout |
| `NODE_UPSTREAM_POOL_TIMEOUT` | `5` s | HTTPX connection pool wait timeout |
| `NODE_UPSTREAM_TOTAL_DEADLINE` | `15` s | Bounded end-to-end `asyncio.timeout` per forwarded request |
| `NODE_UPSTREAM_HEALTH_TIMEOUT` | `2.5` s | Bounded readiness probe timeout per backend |
| `NODE_UPSTREAM_MAX_CONNECTIONS` | `100` | Shared HTTPX max concurrent connections |
| `NODE_UPSTREAM_MAX_KEEPALIVE_CONNECTIONS` | `20` | Shared HTTPX keep-alive pool size |
| `NODE_UPSTREAM_MAX_RESPONSE_BYTES` | `10485760` | Maximum buffered upstream JSON response (`10 MiB`) |

| HTTP Status | `detail.code` | Origin & Meaning |
|---|---|---|
| `400` | `FILTER_REQUIRED` | Forwarded from backend when no business filter is given |
| `401` | `UNAUTHORIZED` | Invalid/missing external Gateway Bearer token (`WWW-Authenticate: Bearer`) |
| `404` | `ROUTE_NOT_FOUND` | Unsupported public route |
| `405` | `METHOD_NOT_ALLOWED` | Unsupported HTTP method |
| `422` | `VALIDATION_ERROR` | Gateway param allowlist violation or backend validation error |
| `422` | `INVALID_DATE_RANGE` | Forwarded from backend on reversed date/time range |
| `500` | `INTERNAL_ERROR` | Unexpected sanitized Gateway error |
| `502` | `UPSTREAM_ERROR` | Malformed, oversized, non-JSON, redirect, or unexpected upstream response |
| `502` | `UPSTREAM_AUTH_ERROR` | Upstream rejected the Gateway's configured internal Bearer token |
| `503` | `DATABASE_UNAVAILABLE` / `DATABASE_BUSY` / `QUERY_TIMEOUT` | Forwarded sanitized backend database errors |
| `503` | `UPSTREAM_UNAVAILABLE` | Internal backend unreachable or connection pool exhausted |
| `504` | `UPSTREAM_TIMEOUT` | Upstream exceeded read timeout or overall deadline |

---

## 6. Health Checks & Sanitized Logging

- **`GET /live`** (`HTTP 200`, no backend calls): `{"status": "ok", "service": "node-gateway"}`
- **`GET /health`** (`HTTP 200` when all backends ready, `HTTP 503` otherwise):
  ```json
  {
    "status": "ok",
    "services": {
      "bhxh": "ready",
      "camera": "ready"
    }
  }
  ```
  Failure of one backend degrades `/health` to `503` while allowing valid requests to the remaining healthy backend to succeed independently.
- **Request ID & Logging:** Returns `X-Request-ID` on every response (validates client header `^[A-Za-z0-9._-]{1,64}$` or generates UUIDv4 hex). Logs only `request_id`, `method`, `route` template, `status`, `duration_ms`, `target`, and `error_code` (`--no-access-log` enabled; never logs `Authorization`, tokens, query strings, bodies, or PII).

---

## 7. Example Requests (Placeholders Only)

```bash
# Liveness & readiness
curl -s http://127.0.0.1:8088/live
curl -s http://127.0.0.1:8088/health

# BHXH query through NODE Gateway
curl \
  -H "Authorization: Bearer <NODE_GATEWAY_TOKEN>" \
  "http://127.0.0.1:8088/api/v1/bhxh?from_date=2026-01-01&page=1&page_size=50"

# Camera observations query through NODE Gateway (URL-encoded Vietnamese road_name)
curl --get \
  -H "Authorization: Bearer <NODE_GATEWAY_TOKEN>" \
  --data-urlencode "road_name=Đại lộ Mai Chí Thọ" \
  --data-urlencode "page=1" \
  --data-urlencode "page_size=50" \
  "http://127.0.0.1:8088/api/v1/camera/observations"
```
