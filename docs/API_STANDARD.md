---
title: Internal Query API Standard (BHXH & Camera v2)
status: current
last_verified: 2026-12-09
scope: STEP-06 (Pre-Node Gateway API Standardization)
---

# Internal Query API Standard (`BHXH` & `Camera v2`)

This document defines the standardized contract shared by the internal read-only PostgreSQL query microservices — **BHXH Query API** ([`services/bhxh_query_api/`](../services/bhxh_query_api/)) and **Camera Query API v2** ([`services/camera_query_api/`](../services/camera_query_api/)) — ahead of Node Gateway integration (**STEP-08**).

> [!IMPORTANT]
> - Legacy **Camera v1** (`GET /health`, `GET /api/v1/camera/observations`, `X-API-Key`, Vietnam `DD-MM-YYYY HH:MM:SS` timestamps) is **preserved unchanged** for backward compatibility and is **not** modified by this standard.
> - **Node Gateway is not implemented yet** (deferred to STEP-08). Internal query APIs must not be exposed directly to external consumers (`OUT`).
> - Full end-to-end integration, parity, and performance verification are deferred to **STEP-14**.

---

## 1. Common Response Contract

All standardized query endpoints return JSON with a deterministic 7-field paginated envelope:

```json
{
  "page": 1,
  "page_size": 50,
  "count": 2,
  "total_records": 120,
  "total_pages": 3,
  "has_next": true,
  "data": []
}
```

| Field | JSON Type | Meaning |
|---|---|---|
| `page` | `integer` (`>= 1`) | Requested 1-based page number |
| `page_size` | `integer` (`1..100`) | Requested page size |
| `count` | `integer` (`>= 0`) | Exact number of records in `data` (`len(data)`) |
| `total_records` | `integer` (`>= 0`) | Total matching records observed in the request's snapshot transaction |
| `total_pages` | `integer` (`>= 0`) | `ceil(total_records / page_size)` (`0` when `total_records == 0`) |
| `has_next` | `boolean` | `page < total_pages` |
| `data` | `array<object>` | Source-specific operational records (`extra="forbid"`, zero Ground Truth fields) |

---

## 2. Standardized Pagination & Transaction Semantics

Both BHXH (`GET /api/v1/bhxh`) and Camera v2 (`GET /api/v2/camera/observations`) enforce identical pagination behavior:

- **Parameters:**
  - `page`: optional strict ASCII integer, default `1`, minimum `1`.
  - `page_size`: optional strict ASCII integer, default `50`, minimum `1`, maximum `100`.
- **Strict integer & overflow validation:**
  - Rejects decimals, scientific notation, Unicode digits, blank values, inputs exceeding `19` digits (`MAX_INT_DIGITS`), and `(page - 1) * page_size > 9,223,372,036,854,775,807` (`MAX_POSTGRES_OFFSET`) with `HTTP 422 VALIDATION_ERROR` before executing any SQL.
- **Unknown & duplicate parameters:** Rejected with `HTTP 422 VALIDATION_ERROR`.
- **At least one business filter required:** Requests omitting all source-specific filters return `HTTP 400 FILTER_REQUIRED` before executing any SQL.
- **Transactional consistency:** Both `SELECT COUNT(*)` and `SELECT <explicit columns> ... LIMIT %s OFFSET %s` run inside a single **`REPEATABLE READ, READ ONLY`** PostgreSQL transaction on one pooled connection (`psycopg_pool.ConnectionPool`).
- **Out-of-range page optimization:** `COUNT(*)` executes first; when `offset >= total_records`, the data `SELECT` is skipped and `HTTP 200` is returned with `count = 0`, `data = []`, `has_next = false`, and preserved `page` / `page_size`.
- **Deterministic ordering:** Every backend defines a total order ending in primary-key tie-breakers:
  - BHXH: `ORDER BY insurance_start_date DESC, insurance_number ASC, employer_tax_token ASC`
  - Camera v2: `ORDER BY observed_at DESC, observation_id ASC`

---

## 3. Standardized Authentication

Each internal backend maintains its **own independent static Bearer Token** (`BHXH_API_BEARER_TOKEN` and `CAMERA_QUERY_V2_BEARER_TOKEN`):

- **Header:** `Authorization: Bearer <token>`
- **Scheme matching:** Case-insensitive (`Bearer`, `bearer`, `BEARER`).
- **Token syntax & length:** Valid RFC 6750 ASCII token characters (`^[A-Za-z0-9\-._~+/]+=*$`), minimum length `32` characters.
- **Comparison:** Case-sensitive constant-time comparison via `hmac.compare_digest()`.
- **Fail-closed startup:** Missing or invalid configured token aborts service startup cleanly (for Camera v2, only when `CAMERA_QUERY_V2_ENABLED=true`).
- **Strict rejection (`HTTP 401 UNAUTHORIZED`, `WWW-Authenticate: Bearer`):**
  - Missing header, invalid token, unsupported scheme, malformed header, non-ASCII characters, duplicate `Authorization` headers, query-string credentials, or `X-API-Key` on v2/BHXH endpoints.
  - Auth runs **before** query parameter validation and business SQL execution.
- **Legacy exception:** Camera v1 (`GET /api/v1/camera/observations`) preserves `X-API-Key` (`CAMERA_QUERY_API_KEY`) unchanged.

---

## 4. Standardized Error Contract

All standardized business endpoints return sanitized JSON errors without exposing SQL, credentials, stack traces, or arbitrary untrusted input:

```json
{
  "detail": {
    "code": "VALIDATION_ERROR",
    "message": "Invalid request parameters"
  }
}
```

| HTTP Status | `detail.code` | Trigger Condition |
|---|---|---|
| `400` | `FILTER_REQUIRED` | No business filter parameter supplied |
| `401` | `UNAUTHORIZED` | Missing, malformed, duplicate, or invalid Bearer token (`WWW-Authenticate: Bearer`) |
| `422` | `VALIDATION_ERROR` | Unknown/duplicate query params, invalid integer/date/timestamp/offset/control char/length/overflow |
| `422` | `INVALID_DATE_RANGE` | Lower date/time bound exceeds upper bound (after normalization where applicable) |
| `500` | `INTERNAL_ERROR` | Unexpected internal, programming, or serialization error |
| `503` | `DATABASE_UNAVAILABLE` | PostgreSQL connection failure, `OperationalError`, `InterfaceError`, closed pool, SQLSTATE `08*` / `57P01-03` |
| `503` | `DATABASE_BUSY` | `psycopg_pool.PoolTimeout` (connection pool exhausted) |
| `503` | `QUERY_TIMEOUT` | `psycopg.errors.QueryCanceled` / SQLSTATE `57014` (`statement_timeout` exceeded) |

> [!NOTE]
> Camera v1 endpoints intentionally preserve their legacy FastAPI/HTTPException response format (no global exception handler is attached to `services/camera_query_api/main.py` that would alter v1 errors).

---

## 5. Liveness and Readiness Semantics

Both backends follow uniform probe semantics while preserving backward-compatible paths:

### Liveness (`GET /live`)
- Unauthenticated, returns `HTTP 200` when the process is alive, **never queries PostgreSQL**:
  - BHXH: `{"status": "ok", "service": "bhxh-query-api"}`
  - Camera: `{"status": "ok", "service": "camera-query-api"}` *(available regardless of `CAMERA_QUERY_V2_ENABLED`)*

### Readiness (Backend-Specific Path, Identical v2 Payload)
- Unauthenticated; verifies pooled DB connectivity (`SELECT 1`) and source table accessibility (`LIMIT 0`):
  - **Healthy (`HTTP 200`):** `{"status": "ok", "database": "connected", "schema": "ready"}`
  - **DB unavailable (`HTTP 503`):** `{"status": "unavailable", "database": "unavailable", "schema": "unknown"}`
  - **DB connected, schema inaccessible (`HTTP 503`):** `{"status": "unavailable", "database": "connected", "schema": "unavailable"}`

| Backend Service | Internal Port | Liveness Endpoint | Standardized Readiness Endpoint | Legacy Health (Preserved) |
|---|---|---|---|---|
| **BHXH Query API** | `8005` | `GET /live` | `GET /health` | N/A |
| **Camera Query API** | `8002` | `GET /live` | `GET /api/v2/camera/health` *(when `CAMERA_QUERY_V2_ENABLED=true`)* | `GET /health` (`{"status":"ok","database":"connected"}`) |

---

## 6. Configuration Conventions

Existing environment variable names are preserved to avoid breaking deployments. Both services enforce identical types, defaults, validation rules, units, and secret masking (`repr` + `safe_summary()`):

| Logical Setting | BHXH Variable | Camera v2 Variable | Default | Unit / Rule |
|---|---|---|---|---|
| Feature flag | *(always enabled)* | `CAMERA_QUERY_V2_ENABLED` | `false` | `true`/`1`/`yes` or `""`/`false`/`0`/`no` |
| Database host | `POSTGRES_HOST` | `CAMERA_QUERY_V2_DB_HOST` | Required | Non-empty host/IP |
| Database port | `POSTGRES_PORT` | `CAMERA_QUERY_V2_DB_PORT` | `5432` | Integer `1..65535` |
| Database name | `POSTGRES_DB` | `CAMERA_QUERY_V2_DB_NAME` | Required | Non-empty DB name |
| Database user | `POSTGRES_USER` | `CAMERA_QUERY_V2_DB_USER` | Required | Least-privilege read-only role (`SELECT` only) |
| Database password | `POSTGRES_PASSWORD` | `CAMERA_QUERY_V2_DB_PASSWORD` | Required | Non-empty, masked in logs/`repr` |
| Backend Bearer token | `BHXH_API_BEARER_TOKEN` | `CAMERA_QUERY_V2_BEARER_TOKEN` | Required | ASCII RFC 6750, length `>= 32`, masked |
| Pool minimum size | `DB_POOL_MIN_SIZE` | `CAMERA_QUERY_V2_POOL_MIN_SIZE` | `2` | Connections (`>= 1`) |
| Pool maximum size | `DB_POOL_MAX_SIZE` | `CAMERA_QUERY_V2_POOL_MAX_SIZE` | `10` | Connections (`>= min_size`) |
| Pool acquisition timeout | `DB_POOL_TIMEOUT` | `CAMERA_QUERY_V2_POOL_TIMEOUT` | `5.0` | Seconds (positive finite float) |
| TCP connect timeout | `DB_CONNECT_TIMEOUT` | `CAMERA_QUERY_V2_CONNECT_TIMEOUT` | `5` | Seconds (integer `>= 1`) |
| SQL statement timeout | `DB_STATEMENT_TIMEOUT_MS` | `CAMERA_QUERY_V2_STATEMENT_TIMEOUT_MS` | `5000` | Milliseconds (integer `>= 1`) |
| Log level | `LOG_LEVEL` | `LOG_LEVEL` | `INFO` | `CRITICAL`, `ERROR`, `WARNING`, `INFO`, `DEBUG` |

> [!NOTE]
> Camera v2 intentionally uses `CAMERA_QUERY_V2_DB_*` variables rather than inheriting `POSTGRES_*` from legacy v1, ensuring strict credential isolation between legacy and v2 pools.

---

## 7. Source-Specific Differences (Preserved Intentionally)

Domain semantics are **not** flattened across incompatible source schemas:

| Dimension | BHXH (`public.social_insurance`) | Camera v2 (`public.camera_observations`) |
|---|---|---|
| **Source columns** | `26` operational columns (zero GT columns) | `21` operational columns (zero GT columns) |
| **Filter parameters** | `from_date`, `to_date`, `province` | `camera_id`, `road_name`, `observed_at_from`, `observed_at_to` |
| **Temporal column** | `insurance_start_date` (`DATE` — episode start date) | `observed_at` (`TIMESTAMPTZ` — event observation timestamp) |
| **Date-only bounds** | Inclusive `YYYY-MM-DD` (`>= from_date`, `<= to_date`) | Vietnam local calendar day (`Asia/Ho_Chi_Minh`): `from` inclusive `00:00:00+07:00`, `to` **exclusive** next-day `00:00:00+07:00` |
| **Explicit datetime bounds** | Not applicable (`DATE` column) | Timezone-aware ISO-8601 normalized to UTC; both `from` (`>=`) and `to` (`<=`) inclusive |
| **Timestamp output format** | ISO `YYYY-MM-DD` dates (`insurance_start_date`, `date_of_birth`) | ISO-8601 **UTC** with `Z` suffix preserving microseconds (`observed_at`, `source_updated_at`) |
| **Special serialization** | `insurance_salary` as exact 2-decimal string (`^\d+\.\d{2}$`); numeric IDs as `TEXT` preserving leading zeros | Finite floats (`latitude`, `longitude`, `confidence_score`, `speed_kph`); `lane_number` as `int`; synthetic image URIs as `TEXT` (not guaranteed downloadable) |

---

## 8. Proposed Node Gateway Route Mapping (Future STEP-08)

```mermaid
flowchart LR
    OUT["External Consumer (OUT)"] -->|"HTTPS + External Bearer Token"| GW["Node Gateway (STEP-08)\nValidates External Token\nInjects Internal Backend Token"]
    GW -->|"GET /api/v1/bhxh\nAuthorization: Bearer <BHXH_API_BEARER_TOKEN>"| BHXH["bhxh-query-api:8005\nReadiness: /health\nLiveness: /live"]
    GW -->|"GET /api/v2/camera/observations\nAuthorization: Bearer <CAMERA_QUERY_V2_BEARER_TOKEN>"| CAM["camera-query-api:8002\nReadiness: /api/v2/camera/health\nLiveness: /live"]
```

| Public Gateway Route | Target Internal Backend Route | Backend Readiness Probe | Backend Liveness Probe |
|---|---|---|---|
| `GET /api/v1/bhxh` | `http://bhxh-query-api:8005/api/v1/bhxh` | `GET /health` | `GET /live` |
| `GET /api/v1/camera/observations` | `http://camera-query-api:8002/api/v2/camera/observations` | `GET /api/v2/camera/health` | `GET /live` |

### Planned Node Gateway Responsibilities (Not Yet Implemented)
1. **External authentication:** Validate external consumer Bearer Token (separate from internal backend tokens).
2. **Routing:** Map public routes to the designated internal backend service and endpoint.
3. **Internal credential injection:** Strip external credentials and inject the target backend's internal Bearer Token (`BHXH_API_BEARER_TOKEN` or `CAMERA_QUERY_V2_BEARER_TOKEN`).
4. **Query parameter forwarding:** Forward allowed query parameters without mutating values or encoding semantics.
5. **Contract preservation:** Pass through the standardized 7-field response envelope and `{"detail": {"code", "message"}}` error envelope cleanly.
6. **Bounded upstream timeouts:** Enforce bounded connect/read timeouts aligned with backend `statement_timeout` (`5000ms`) + pool timeout (`5.0s`).
7. **Backend isolation:** Never expose internal hostnames, ports, PostgreSQL details, or internal credentials in responses or headers.

---

## 9. Example Requests and Responses

### BHXH Query (`GET /api/v1/bhxh`)

```bash
curl -s -H "Authorization: Bearer <BHXH_API_BEARER_TOKEN>" \
  "http://127.0.0.1:8005/api/v1/bhxh?from_date=2025-01-01&to_date=2025-12-31&page=1&page_size=1"
```

```json
{
  "page": 1,
  "page_size": 1,
  "count": 1,
  "total_records": 100,
  "total_pages": 100,
  "has_next": true,
  "data": [
    {
      "insurance_start_date": "2025-06-01",
      "medical_facility_code": "01001",
      "initial_care_facility": "Bệnh viện Demo",
      "insurance_agency_name": "BHXH Thành phố Hà Nội",
      "full_name": "NGUYỄN VĂN DEMO",
      "date_of_birth": "1990-01-15",
      "gender": "Nam",
      "insurance_number": "0123456789",
      "health_insurance_number": "DN4010123456789",
      "ethnicity": "Kinh",
      "residence_commune": "Phường Demo",
      "residence_province": "Thành phố Hà Nội",
      "residence_commune_old": "Phường Demo Cũ",
      "residence_district_old": "Quận Demo",
      "residence_province_old": "Thành phố Hà Nội",
      "residence_commune_new": "Phường Demo",
      "residence_province_new": "Thành phố Hà Nội",
      "residence_address_old": "Số 1 Phố Demo, Quận Demo, Hà Nội",
      "residence_address_new": "Số 1 Phố Demo, Phường Demo, Hà Nội",
      "identity_document_number": "001090000001",
      "identity_document_type": "CCCD",
      "nationality": "Việt Nam",
      "insurance_salary": "12500000.00",
      "occupation": "Kỹ sư phần mềm",
      "employer_name": "Công ty Demo",
      "employer_tax_token": "0100000001"
    }
  ]
}
```

### Camera v2 Query (`GET /api/v2/camera/observations`)

```bash
curl -s -H "Authorization: Bearer <CAMERA_QUERY_V2_BEARER_TOKEN>" \
  "http://127.0.0.1:8002/api/v2/camera/observations?observed_at_from=2026-10-20&observed_at_to=2026-10-26&page=1&page_size=1"
```

```json
{
  "page": 1,
  "page_size": 1,
  "count": 1,
  "total_records": 50000,
  "total_pages": 50000,
  "has_next": true,
  "data": [
    {
      "observation_id": "OBS-DEMO-000001",
      "camera_id": "CAM-HN-DEMO-01",
      "location_code": "LOC-DEMO-001",
      "camera_name": "Camera Demo 01",
      "road_name": "Demo Avenue",
      "province_name": "Thành phố Hà Nội",
      "latitude": 21.028511,
      "longitude": 105.804817,
      "observed_at": "2026-10-26T13:08:58Z",
      "detected_plate_number": "30A00001",
      "detected_plate_color": "white",
      "detected_vehicle_type": "car",
      "confidence_score": 0.985,
      "speed_kph": 42.5,
      "lane_number": 1,
      "image_snapshot_path": "synthetic://camera-ai/demo/frame.jpg",
      "observation_direction": "N",
      "camera_location_address": "Demo Street, Hà Nội",
      "camera_managing_agency": "Demo Traffic Control Center",
      "source_updated_at": "2026-10-26T13:09:05Z",
      "plate_crop_image_path": "synthetic://camera-ai/demo/plate_crop.jpg"
    }
  ]
}
```

### Standardized Error Response Example (`HTTP 400 FILTER_REQUIRED`)

```json
{
  "detail": {
    "code": "FILTER_REQUIRED",
    "message": "At least one of camera_id, road_name, observed_at_from, or observed_at_to is required"
  }
}
```

---

## 10. Remaining Limitations & Deferred Work

- **Node Gateway & Network Isolation (STEP-08 + STEP-09):** Implemented in [`services/node_gateway/`](../services/node_gateway/) and [`docker-compose.gateway.yml`](../docker-compose.gateway.yml) (see [`docs/NODE_GATEWAY.md`](NODE_GATEWAY.md) and [`docs/NETWORK_SECURITY.md`](NETWORK_SECURITY.md)); runtime & security verification deferred to **STEP-14**.
- **Automatic Schema Initialization (STEP-07):** Implemented via the one-shot `schema-initializer` service in [`docker-compose.query.yml`](../docker-compose.query.yml) (see [`docs/SCHEMA_INITIALIZATION.md`](SCHEMA_INITIALIZATION.md)); runtime verification is deferred to STEP-14, and API services remain strictly read-only.
- **S3 Object Storage & Batch Delivery (STEP-10 + STEP-11):** Implemented for Telecom and Vehicle CSV batches via `object-storage`, `storage-initializer`, `batch-uploader`, `batch-api`, and `node-gateway` streaming proxy (see [`docs/S3_OBJECT_STORAGE.md`](S3_OBJECT_STORAGE.md) and [`docs/BATCH_DELIVERY_API.md`](BATCH_DELIVERY_API.md)); OUT Consumer (`STEP-12+`) and runtime testing (`STEP-14`) remain pending.
- **Deep `OFFSET` pagination:** Performance degrades linearly on very deep offsets; cursor/keyset pagination is out of current scope.
- **Cross-request snapshot stability:** Multi-page traversal across separate HTTP requests assumes stable source data.
- **Static Bearer Tokens:** Single static environment token per service; token rotation/key management is deferred.
- **Deferred Testing (STEP-14):** Live integration tests after STEP-06 standardization, full 50,000-row Camera API/SQL parity, real PostgreSQL failure injection for Camera v2, and 1,000,000-row index performance benchmarks are deferred to **STEP-14**.
