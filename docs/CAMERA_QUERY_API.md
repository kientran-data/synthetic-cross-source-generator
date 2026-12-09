---
title: Camera Query API Specification & Operations Guide
status: current
last_verified: 2026-12-09
scope: STEP-05 (Implementation Complete — Isolated Verification, Pre-Node Gateway)
---

# Camera Query API (`services/camera_query_api/`)

Read-only FastAPI microservice providing access to synthetic Vietnamese AI traffic camera / ANPR observation records stored in PostgreSQL 17 (`public.camera_observations`).

> [!IMPORTANT]
> Status: **`IMPLEMENTATION_COMPLETE`** (not `FINAL_ACCEPTANCE_PASS` and not production-ready). Comprehensive regression, full-dataset parity, performance, and security acceptance testing are formally deferred to **STEP-14**. This service is **not integrated into production**, **not enabled in the root `docker-compose.yml`**, **not automatically migrated onto the main PostgreSQL database**, and **must not be exposed directly to external consumers** because the **Node Gateway is not implemented yet**.

---

## 1. Service Purpose

`camera-query-api` provides a deterministic, authenticated, read-only HTTP interface over the synthetic AI Camera operational source dataset (`output/sources/src_camera_observation.csv` loaded into `public.camera_observations`), enforcing:

- **Full backward compatibility for legacy v1** (`GET /health`, `GET /api/v1/camera/observations`, `X-API-Key` authentication, Vietnam wall-clock timestamp strings `DD-MM-YYYY HH:MM:SS`).
- **Feature-flagged v2 query engine** (`CAMERA_QUERY_V2_ENABLED=false` by default) adding `road_name` filtering, optional `camera_id`, strict page-based pagination with `total_records`/`total_pages`/`has_next`, static Bearer Token authentication, `psycopg_pool.ConnectionPool`, and `REPEATABLE READ, READ ONLY` transactional consistency.
- **Strict Ground Truth isolation:** only the 21 operational source columns are returned; zero Ground Truth fields (`person_id`, `vehicle_id`, `trip_id`, `registered_owner_person_id`, `source_row_index`) are ever selected or exposed.

---

## 2. Current Camera API Architecture

```mermaid
flowchart LR
    V1Client["Legacy Consumer"] -->|"GET /api/v1/camera/observations\nX-API-Key: <KEY>"| API["Camera Query API\n(FastAPI + Uvicorn, :8002, non-root)"]
    V2Client["Authorized v2 Consumer / Test Client"] -->|"GET /api/v2/camera/observations\nAuthorization: Bearer <TOKEN>"| API
    API -->|"v1 path (always active)\nper-request psycopg.connect()"| PG["PostgreSQL 17\npublic.camera_observations"]
    API -->|"v2 path (only when CAMERA_QUERY_V2_ENABLED=true)\nv2_auth -> v2_schemas -> v2_queries -> v2_database\nConnectionPool (min=2, max=10, REPEATABLE READ, READ ONLY)"| PG
```

- **Runtime stack (verified in `camera-query-api:step05d-test`):** Python `3.13.18`, FastAPI `0.115.12`, Uvicorn `0.34.0` (`--workers 1 --no-access-log`), Psycopg `3.2.6` (`psycopg[binary]`), `psycopg-pool==3.3.4`, Pydantic `2.14.4`, `python-dotenv==1.2.4`.
- **Module layout (`services/camera_query_api/`):**
  - `main.py` — Application factory (`create_app()`), feature-flagged `lifespan` (`asyncio.to_thread`), legacy `GET /health` and `GET /api/v1/camera/observations`, and conditional registration of v2 router.
  - `v2_config.py` — Feature flag parser (`is_v2_enabled()`), immutable `CameraV2Settings` using explicit `CAMERA_QUERY_V2_*` environment variables, strict validation, and secret masking.
  - `v2_database.py` — Synchronous `psycopg_pool.ConnectionPool` (`min_size=2`, `max_size=10`), `REPEATABLE READ, READ ONLY` transaction context manager (`read_only_repeatable_read_transaction`), and SQLSTATE/Psycopg error classification.
  - `v2_auth.py` — Fail-closed static Bearer Token dependency (`HTTPBearer` + `hmac.compare_digest()`).
  - `v2_schemas.py` — Strict query parameter validation (`camera_id`, `road_name`, `observed_at_from`, `observed_at_to`, `page`, `page_size`), Vietnam/UTC boundary normalization, strict RFC 3339 timezone offset validation, UTC microsecond-preserving serializer, and Pydantic v2 response models (`extra="forbid"`).
  - `v2_queries.py` — Explicit 21-column allowlist (`CAMERA_OBSERVATION_COLUMNS`), static parameterized SQL builder, and `offset >= total_records` skip-`SELECT` optimization.
  - `v2_routes.py` — FastAPI `APIRouter` registering `GET /api/v2/camera/health` and `GET /api/v2/camera/observations`.

---

## 3. Legacy v1 Contract (Backward Compatible)

Legacy v1 behavior is **preserved unchanged** in both `CAMERA_QUERY_V2_ENABLED=false` and `CAMERA_QUERY_V2_ENABLED=true` modes:

- **Endpoint:** `GET /api/v1/camera/observations`
- **Authentication:** `X-API-Key` header (`CAMERA_QUERY_API_KEY`, validated at import time to have length `>= 16`). Missing or invalid key returns `HTTP 401` (`{"detail": "Invalid or missing API key"}`).
- **Parameters:**
  - `camera_id` (required, length `1..128`, trimmed; whitespace-only returns `HTTP 422`).
  - `observed_at_from` (optional; accepts `YYYY-MM-DD` interpreted in `Asia/Ho_Chi_Minh` or timezone-aware ISO-8601 datetime; naive datetimes rejected with `HTTP 422`).
  - `observed_at_to` (optional; accepts `YYYY-MM-DD` as `< next_day 00:00:00+07:00` or timezone-aware ISO-8601 datetime as `<`; naive datetimes rejected with `HTTP 422`).
  - `limit` (default `20`, range `1..100`).
  - `offset` (default `0`, `>= 0`).
  - Unknown query parameters follow FastAPI default v1 behavior (ignored).
- **Ordering:** `ORDER BY observed_at DESC, observation_id ASC`.
- **Response envelope:** `{"count": <int>, "limit": <int>, "offset": <int>, "data": [<21-field objects>]}`.
- **Legacy timestamp format:** `observed_at` and `source_updated_at` serialized as Vietnam local wall-clock strings `DD-MM-YYYY HH:MM:SS` (e.g., `"22-10-2026 08:15:30"`).
- **Legacy health endpoint:** `GET /health` returns `{"status": "ok", "database": "connected"}` (`HTTP 200`) when PostgreSQL responds to `SELECT 1`, or `HTTP 503` (`{"detail": "Database unavailable"}`) otherwise.

---

## 4. New v2 Contract

Enabled only when `CAMERA_QUERY_V2_ENABLED=true`:

- **Endpoint:** `GET /api/v2/camera/observations`
- **Authentication:** Static Bearer Token (`Authorization: Bearer <token>`).
- **Parameters (unknown or duplicate parameters rejected with `HTTP 422`; at least one business filter required or `HTTP 400 FILTER_REQUIRED`):**
  - `camera_id` — optional exact match filter (trimmed, max `128` chars, no control chars).
  - `road_name` — optional exact match filter (trimmed, max `256` chars, no control chars). **`road_name` is the text road name column, not a numeric `road_id`.**
  - `observed_at_from` — optional lower time bound (`YYYY-MM-DD` or timezone-aware ISO-8601 datetime).
  - `observed_at_to` — optional upper time bound (`YYYY-MM-DD` or timezone-aware ISO-8601 datetime).
  - `page` — optional positive integer, default `1`.
  - `page_size` — optional integer `1..100`, default `50`.
- **Ordering:** `ORDER BY observed_at DESC, observation_id ASC`.
- **Response envelope (fabricated/redacted sample):**
  ```json
  {
    "page": 1,
    "page_size": 50,
    "count": 1,
    "total_records": 1,
    "total_pages": 1,
    "has_next": false,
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
        "observed_at": "2026-10-22T01:15:30Z",
        "detected_plate_number": "30A00001",
        "detected_plate_color": "white",
        "detected_vehicle_type": "car",
        "confidence_score": 0.985,
        "speed_kph": 42.5,
        "lane_number": 1,
        "image_snapshot_path": "s3://synthetic-camera-bucket/demo/2026/10/22/obs-demo-000001.jpg",
        "observation_direction": "N",
        "camera_location_address": "Demo Street, Demo Ward, Hà Nội",
        "camera_managing_agency": "Demo Traffic Control Center",
        "source_updated_at": "2026-10-22T01:15:35Z",
        "plate_crop_image_path": "s3://synthetic-camera-bucket/demo/2026/10/22/obs-demo-000001-plate.jpg"
      }
    ]
  }
  ```
- **v2 output timestamps:** `observed_at` and `source_updated_at` are always ISO-8601 **UTC** strings with a `Z` suffix, preserving available microsecond precision (e.g., `"2026-10-22T01:15:30Z"`, `"2026-10-22T01:15:30.000001Z"`, `"2026-10-22T01:15:30.999999Z"`).

---

## 5. Feature Flag Behavior

Controlled by `CAMERA_QUERY_V2_ENABLED`:

- **Default:** `false` (**v2 is disabled by default**).
- **Accepted values (case-insensitive, trimmed):**
  - Disabled: unset, `""`, `"false"`, `"0"`, `"no"`
  - Enabled: `"true"`, `"1"`, `"yes"`
  - Any other value raises `ValueError` / `RuntimeError` at startup (fail-closed).
- **When disabled (`false`):**
  - v2 environment variables (`CAMERA_QUERY_V2_*`) are **not required** and ignored even if invalid values exist in the environment.
  - No v2 `ConnectionPool` is created or started.
  - `/api/v2/camera/health` and `/api/v2/camera/observations` are **not registered** (return `HTTP 404`) and do not appear in `/openapi.json`.
  - Legacy `/health` and `/api/v1/camera/observations` operate identically to the pre-STEP-05 implementation.
- **When enabled (`true`):**
  - `CameraV2Settings.from_env()` validates explicit `CAMERA_QUERY_V2_*` configuration at startup; missing or invalid values abort startup cleanly (fail-closed).
  - `ConnectionPool` is opened and verified (`SELECT 1`) during lifespan startup via `asyncio.to_thread`; any failure cleans up partially initialized resources before raising.
  - `/api/v2/camera/health` and `/api/v2/camera/observations` are registered alongside preserved legacy v1 endpoints.

---

## 6. All Application Endpoints

| Method | Path | Active When | Auth | Purpose |
|---|---|---|---|---|
| `GET` | `/live` | Always | None | Standardized liveness probe; never queries PostgreSQL (`{"status":"ok","service":"camera-query-api"}`) |
| `GET` | `/health` | Always (v1) | None | Legacy PostgreSQL connectivity probe (`SELECT 1`) |
| `GET` | `/api/v1/camera/observations` | Always (v1) | `X-API-Key` | Legacy camera-ID observation query (VN local timestamps) |
| `GET` | `/api/v2/camera/health` | `v2=true` only | None | v2 readiness probe; verifies v2 pool (`SELECT 1`) and all 21 source columns (`LIMIT 0`) |
| `GET` | `/api/v2/camera/observations` | `v2=true` only | **Bearer Token** | Paginated, multi-filter read-only query (UTC timestamps) |

### `GET /api/v2/camera/health` responses
- **HTTP `200` (healthy):** `{"status": "ok", "database": "connected", "schema": "ready"}`
- **HTTP `503` (DB unreachable or pool closed):** `{"status": "unavailable", "database": "unavailable", "schema": "unknown"}`
- **HTTP `503` (DB connected, table or column inaccessible):** `{"status": "unavailable", "database": "connected", "schema": "unavailable"}`

---

## 7. Authentication Mechanisms

- **Legacy v1 (`GET /api/v1/camera/observations`):**
  - Header `X-API-Key: <CAMERA_QUERY_API_KEY>` compared via `hmac.compare_digest()`.
  - Cannot be used to authenticate v2 endpoints.
- **New v2 (`GET /api/v2/camera/observations`):**
  - Header `Authorization: Bearer <CAMERA_QUERY_V2_BEARER_TOKEN>`.
  - Scheme matching is **case-insensitive** (`Bearer`, `bearer`, `BEARER`).
  - Token matching is **case-sensitive**, constant-time via `hmac.compare_digest()`.
  - Configured token must satisfy RFC 6750 ASCII syntax (`^[A-Za-z0-9\-._~+/]+=*$`), length `>= 32`, with no whitespace, control chars, or Unicode characters.
  - Missing, malformed, non-ASCII, duplicate `Authorization` headers, unsupported schemes (`Basic`, `Digest`), URL query-string tokens, or `X-API-Key` are rejected with `HTTP 401`, `WWW-Authenticate: Bearer`, and `{"detail": {"code": "UNAUTHORIZED", "message": "Missing or invalid Bearer token"}}` **before** parameter validation or business SQL execution.
- **Unauthenticated probes:** `/live`, `/health`, and `/api/v2/camera/health` require no credentials and never return observation data or secrets.

---

## 8. Environment Variables and Defaults

### Legacy v1 Variables

| Variable | Default | Notes |
|---|---|---|
| `POSTGRES_HOST` | `127.0.0.1` | PostgreSQL host for v1 per-request connection |
| `POSTGRES_PORT` | `5432` | PostgreSQL port |
| `POSTGRES_DB` | `synthetic_db` | PostgreSQL database name |
| `POSTGRES_USER` | `synthetic_user` | PostgreSQL user |
| `POSTGRES_PASSWORD` | Required (`os.environ`) | PostgreSQL password for v1 |
| `CAMERA_QUERY_API_KEY` | Required (`>= 16` chars) | Legacy v1 `X-API-Key` secret (checked at module import) |

### Feature-Flagged v2 Variables (isolated; required/validated only when `CAMERA_QUERY_V2_ENABLED=true`)

`CameraV2Settings.from_env()` intentionally requires explicit `CAMERA_QUERY_V2_*` variables and **does not inherit legacy `POSTGRES_*` credentials** or load `.env` implicitly:

| Variable | Required / Default | Validation Rules |
|---|---|---|
| `CAMERA_QUERY_V2_ENABLED` | `false` | `true`/`1`/`yes` or `""`/`false`/`0`/`no` |
| `CAMERA_QUERY_V2_DB_HOST` | Required when v2 enabled | Non-empty hostname or IP |
| `CAMERA_QUERY_V2_DB_PORT` | `5432` | Integer `1..65535` |
| `CAMERA_QUERY_V2_DB_NAME` | Required when v2 enabled | Non-empty database name |
| `CAMERA_QUERY_V2_DB_USER` | Required when v2 enabled | Non-empty least-privilege read-only DB role |
| `CAMERA_QUERY_V2_DB_PASSWORD` | Required when v2 enabled | Non-empty; masked in `repr`, excluded from logs/responses |
| `CAMERA_QUERY_V2_BEARER_TOKEN` | Required when v2 enabled | `>= 32` chars, ASCII `[A-Za-z0-9\-._~+/]+=*`, masked in `repr`/logs |
| `CAMERA_QUERY_V2_POOL_MIN_SIZE` | `2` | Integer `>= 1` |
| `CAMERA_QUERY_V2_POOL_MAX_SIZE` | `10` | Integer `>= CAMERA_QUERY_V2_POOL_MIN_SIZE` |
| `CAMERA_QUERY_V2_POOL_TIMEOUT` | `5.0` | Positive finite seconds |
| `CAMERA_QUERY_V2_CONNECT_TIMEOUT` | `5` | Integer seconds `>= 1` |
| `CAMERA_QUERY_V2_STATEMENT_TIMEOUT_MS` | `5000` | Integer milliseconds `>= 1` |
| `LOG_LEVEL` | `INFO` | `CRITICAL`, `ERROR`, `WARNING`, `INFO`, or `DEBUG` |

---

## 9. PostgreSQL Source Schema

- **Table:** `public.camera_observations` (`21` source columns, zero Ground Truth columns)
- **Primary Key:** `observation_id` (`TEXT`, `camera_observations_pkey`)
- **Isolated test baseline (`synthetic-camera-schema-test`):**
  - PostgreSQL `17`
  - `50,000` rows (`50,000` distinct `observation_id`), `20` cameras, `4` roads, `1` province (`Thành phố Hà Nội`)
  - `observed_at` span (UTC): `2026-10-19T23:00:02Z` through `2026-10-26T13:08:58Z` (Vietnam local dates `2026-10-20` through `2026-10-26`)
- **No automatic data loading** and **no automatic DDL/migration execution** are performed by `camera-query-api`.

---

## 10. All 21 Response Fields and Types

| # | Field Name | PostgreSQL Type | v2 JSON Type | Notes |
|---|---|---|---|---|
| 1 | `observation_id` | `TEXT` (PK) | `string` | Unique observation identifier; tie-breaker (`ASC`) |
| 2 | `camera_id` | `TEXT` | `string` | Camera identifier |
| 3 | `location_code` | `TEXT` | `string` | Location code |
| 4 | `camera_name` | `TEXT` | `string` | Display name of camera |
| 5 | `road_name` | `TEXT` | `string` | Vietnamese road name (**not** `road_id`) |
| 6 | `province_name` | `TEXT` | `string` | Province/city name |
| 7 | `latitude` | `DOUBLE PRECISION` | `number` | Finite WGS84 latitude |
| 8 | `longitude` | `DOUBLE PRECISION` | `number` | Finite WGS84 longitude |
| 9 | `observed_at` | `TIMESTAMPTZ` | `string` | Event observation time (v2: ISO-8601 UTC `Z`; v1: `DD-MM-YYYY HH:MM:SS` VN) |
| 10 | `detected_plate_number` | `TEXT` | `string` | Uppercase alphanumeric plate (`[A-Z0-9]+`) |
| 11 | `detected_plate_color` | `TEXT` | `string` | Detected plate color |
| 12 | `detected_vehicle_type` | `TEXT` | `string` | Detected vehicle class |
| 13 | `confidence_score` | `DOUBLE PRECISION` | `number` | Finite ANPR confidence score |
| 14 | `speed_kph` | `DOUBLE PRECISION` | `number` | Finite estimated speed (km/h) |
| 15 | `lane_number` | `INTEGER` | `integer` | Lane index |
| 16 | `image_snapshot_path` | `TEXT` | `string` | Synthetic snapshot URI (**not guaranteed downloadable image**) |
| 17 | `observation_direction` | `TEXT` | `string` | Direction code |
| 18 | `camera_location_address` | `TEXT` | `string` | Vietnamese address string |
| 19 | `camera_managing_agency` | `TEXT` | `string` | Managing agency name |
| 20 | `source_updated_at` | `TIMESTAMPTZ` | `string` | Source update timestamp (v2: ISO-8601 UTC `Z`; v1: `DD-MM-YYYY HH:MM:SS` VN) |
| 21 | `plate_crop_image_path` | `TEXT` | `string` | Synthetic plate crop URI (**not guaranteed downloadable image**) |

> [!NOTE]
> `observed_at` is the **event observation time** (used for filtering and ordering). `source_updated_at` is the **source record update time** (used by `camera_publisher` streaming checkpoints, not v2 query filtering). Synthetic `image_snapshot_path` and `plate_crop_image_path` values are symbolic paths and are **not guaranteed downloadable images**.

---

## 11. Camera ID Filtering

- Parameter: `camera_id` (optional in v2 if another filter is provided; required in v1).
- Behavior in v2: O(1) raw length guard (`> 512`), control-char rejection, leading/trailing whitespace trimmed, empty or trimmed length `> 128` rejected with `HTTP 422 VALIDATION_ERROR`.
- SQL predicate: parameterized exact equality `camera_id = %s` (SQL-injection safe).

---

## 12. Road Name Filtering

- Parameter: `road_name` (v2 only, optional if another filter is provided).
- **`road_name` is not `road_id`:** it matches the exact Vietnamese text value in `public.camera_observations.road_name`.
- Behavior: O(1) raw length guard (`> 1024`), control-char rejection, leading/trailing whitespace trimmed, empty or trimmed length `> 256` rejected with `HTTP 422 VALIDATION_ERROR`.
- SQL predicate: parameterized exact equality `road_name = %s`. Can be combined freely with `camera_id` and time bounds.

---

## 13. Time-Range Filtering

- Parameters: `observed_at_from` and `observed_at_to` (optional if another filter is provided), filtering `public.camera_observations.observed_at` (`TIMESTAMPTZ`).
- Accepts either:
  1. **Date-only** ASCII `YYYY-MM-DD`, or
  2. **Explicit timezone-aware ISO-8601 datetime** `YYYY-MM-DD[T ]HH:MM:SS[.ffffff](Z|[+-](00..23):(00..59))`.
- **Rejected with `HTTP 422 VALIDATION_ERROR`:** naive datetimes (no timezone), non-ISO formats (`DD-MM-YYYY`), Unicode digits, invalid calendar dates (e.g., `2025-02-29`), invalid timezone offsets (e.g., `+24:00`, `+07:60`), empty strings, strings `> 64` chars, and unrepresentable extreme boundaries (`9999-12-31` upper bound, `0001-01-01` lower bound, `0001-01-01T00:00:00+07:00`, `9999-12-31T23:59:59-07:00`).
- **Reversed range validation (after UTC normalization):**
  - If `observed_at_to` is exclusive (date-only): requires `from_utc < to_utc`, else `HTTP 422 INVALID_DATE_RANGE`.
  - If `observed_at_to` is inclusive (explicit datetime): requires `from_utc <= to_utc` (equal bounds allowed), else `HTTP 422 INVALID_DATE_RANGE`.

---

## 14. Date-Only Timezone Semantics (v2)

- **Date-only parameters use Vietnam calendar days (`Asia/Ho_Chi_Minh`, UTC+07:00):**
  - `observed_at_from=YYYY-MM-DD` → inclusive lower bound `observed_at >= YYYY-MM-DD 00:00:00+07:00` (e.g., `2026-10-20` → `2026-10-19T17:00:00Z`).
  - `observed_at_to=YYYY-MM-DD` → **exclusive** upper bound `observed_at < (YYYY-MM-DD + 1 day) 00:00:00+07:00` (e.g., `2026-10-26` → `2026-10-26T17:00:00Z`).
- Setting `observed_at_from=2026-10-20&observed_at_to=2026-10-26` captures the exact 7-day Vietnam calendar window `[2026-10-19T17:00:00Z, 2026-10-26T17:00:00Z)`, including every record with fractional seconds up to `23:59:59.999999+07:00`.

---

## 15. Explicit Datetime Timezone Semantics (v2)

- Explicit timezone-aware datetime parameters are normalized to UTC:
  - `observed_at_from` → **inclusive** (`observed_at >= %s`).
  - `observed_at_to` → **inclusive** (`observed_at <= %s`).
- Equivalent instants in different offsets (e.g., `2026-10-22T08:15:30+07:00` and `2026-10-22T01:15:30Z`) normalize to the exact same UTC instant.
- Equal explicit bounds (`observed_at_from == observed_at_to`) are allowed and match records at that exact instant.
- **Mixed bounds** (one date-only, one explicit datetime) are validated after UTC normalization and preserve exclusive upper bound only when `observed_at_to` is date-only.
- **Output timestamps in v2 always use UTC (`Z` suffix)** and preserve available PostgreSQL microsecond precision without rounding.

---

## 16. Pagination and `total_records`

- Parameters: `page` (default `1`, `>= 1`), `page_size` (default `50`, `1..100`).
- Strict ASCII integer parsing rejects decimals, scientific notation, Unicode digits, strings exceeding `19` digits, and `(page - 1) * page_size > 2^63 - 1` (`MAX_POSTGRES_OFFSET`).
- Derived fields:
  - `count = len(data)`
  - `total_pages = ceil(total_records / page_size)` (`0` when `total_records == 0`)
  - `has_next = (page < total_pages)`
- **Large out-of-range `OFFSET` optimization:** `COUNT(*)` runs first; if `offset >= total_records`, the data `SELECT` is skipped and `HTTP 200` is returned with `count=0`, `data=[]`, `has_next=false`, and the requested `page`/`page_size`.
- **Pagination assumption:** Pagination across separate HTTP requests assumes stable source data.

---

## 17. Error Response Contract (v2)

All v2 error responses use `{"detail": {"code": "<CODE>", "message": "<SAFE_MESSAGE>"}}` without leaking secrets, stack traces, SQL, or arbitrary user input:

| HTTP Status | `detail.code` | Cause |
|---|---|---|
| `400` | `FILTER_REQUIRED` | None of `camera_id`, `road_name`, `observed_at_from`, `observed_at_to` provided |
| `401` | `UNAUTHORIZED` | Missing/invalid/malformed/duplicate Bearer token (`WWW-Authenticate: Bearer`) |
| `422` | `VALIDATION_ERROR` | Unknown/duplicate params, invalid ints/dates/offsets/control chars/lengths/overflow |
| `422` | `INVALID_DATE_RANGE` | Normalized `observed_at_from` exceeds `observed_at_to` |
| `503` | `DATABASE_BUSY` | `psycopg_pool.PoolTimeout` (connection pool exhausted) |
| `503` | `DATABASE_UNAVAILABLE` | `psycopg.OperationalError` / `InterfaceError` / `PoolNotOpenError` / SQLSTATE `08*`, `57P01-03` |
| `503` | `QUERY_TIMEOUT` | `psycopg.errors.QueryCanceled` / SQLSTATE `57014` (`statement_timeout`) |
| `500` | `INTERNAL_ERROR` | Unexpected database/programming/runtime error (sanitized) |

Legacy v1 endpoints preserve their original FastAPI/HTTPException error responses unchanged.

---

## 18. Transaction Consistency Guarantees

- Every v2 business query acquires a pooled connection inside a single **`REPEATABLE READ, READ ONLY`** transaction (`SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY`).
- Both `SELECT COUNT(*)` and `SELECT <21 explicit columns> ... LIMIT %s OFFSET %s` execute inside that same snapshot transaction, guaranteeing internal consistency between `total_records` and `data` within a single HTTP request.
- Session-level `statement_timeout` (default `5000ms`) and `default_transaction_read_only=on` are applied per connection; errors roll back cleanly and release the connection back to the pool.
- Pagination across separate HTTP requests uses separate snapshots and assumes stable source data.

---

## 19. Existing and New Indexes

| Index Name | Definition | Origin / Purpose |
|---|---|---|
| `camera_observations_pkey` | `PRIMARY KEY (observation_id)` | Existing — point lookup & deterministic tie-breaker |
| `idx_camera_observations_camera_observed` | `(camera_id, observed_at DESC, observation_id ASC)` | Existing — v1/v2 `camera_id` + time + deterministic order |
| `idx_camera_observations_source_updated` | `(source_updated_at ASC, observation_id ASC)` | Existing — `camera_publisher` checkpoint streaming |
| `idx_camera_observations_road_observed` | `(road_name, observed_at DESC, observation_id ASC)` | **New (`002_camera_query_indexes.sql`)** — v2 `road_name` + time + deterministic order |
| `idx_camera_observations_observed` | `(observed_at DESC, observation_id ASC)` | **New (`002_camera_query_indexes.sql`)** — v2 global time-range + deterministic order |

---

## 20. Index Migration Instructions

Migration script: [`database/migrations/002_camera_query_indexes.sql`](../database/migrations/002_camera_query_indexes.sql)

```sql
CREATE INDEX IF NOT EXISTS idx_camera_observations_road_observed
ON public.camera_observations
(road_name, observed_at DESC, observation_id ASC);

CREATE INDEX IF NOT EXISTS idx_camera_observations_observed
ON public.camera_observations
(observed_at DESC, observation_id ASC);
```

- **No automatic application of migration DDL:** the API never executes DDL.
- **Idempotency:** verified safe to re-execute in the isolated test database (`synthetic-camera-schema-test`) with zero duplicate indexes and zero data mutations.
- **Isolated database execution example:**
  ```powershell
  Get-Content database/migrations/002_camera_query_indexes.sql -Raw |
    docker exec -i synthetic-camera-schema-test psql -v ON_ERROR_STOP=1 -U postgres -d postgres
  ```
- **Main database policy:** Do **not** apply `002_camera_query_indexes.sql` to `synthetic-postgres` without explicit approval. Formal index benchmarking on the 1,000,000-row main dataset is deferred to **STEP-14**.

---

## 21. Docker Build and Isolated Runtime Instructions

### Build image
```powershell
docker build -t camera-query-api:step05d-test services/camera_query_api
```

### Run isolated container (v2 enabled, no published host ports)
```powershell
docker run -d --name synthetic-camera-api-test `
  --network container:synthetic-camera-schema-test `
  -e POSTGRES_HOST=127.0.0.1 `
  -e POSTGRES_PORT=5432 `
  -e POSTGRES_DB=postgres `
  -e POSTGRES_USER=camera_query_ro `
  -e POSTGRES_PASSWORD="<RO_PASSWORD>" `
  -e CAMERA_QUERY_API_KEY="<V1_API_KEY_16_PLUS_CHARS>" `
  -e CAMERA_QUERY_V2_ENABLED=true `
  -e CAMERA_QUERY_V2_DB_HOST=127.0.0.1 `
  -e CAMERA_QUERY_V2_DB_PORT=5432 `
  -e CAMERA_QUERY_V2_DB_NAME=postgres `
  -e CAMERA_QUERY_V2_DB_USER=camera_query_ro `
  -e CAMERA_QUERY_V2_DB_PASSWORD="<RO_PASSWORD>" `
  -e CAMERA_QUERY_V2_BEARER_TOKEN="<V2_BEARER_TOKEN_32_PLUS_CHARS>" `
  camera-query-api:step05d-test
```

- Container defaults: Python `3.13-slim`, non-root user `appuser` (UID `10001`), port `8002`, `--workers 1 --no-access-log`.

---

## 22. Manual Testing Instructions

Execute read-only requests using secret placeholders:

```bash
# Liveness, legacy v1 & v2 readiness
curl -s http://127.0.0.1:8002/live
curl -s http://127.0.0.1:8002/health
curl -s http://127.0.0.1:8002/api/v2/camera/health

# Legacy v1 (X-API-Key, VN local timestamps)
curl -s -H "X-API-Key: <YOUR_V1_API_KEY>" \
  "http://127.0.0.1:8002/api/v1/camera/observations?camera_id=CAM-HN-001&limit=2&offset=0"

# New v2 (Bearer token, VN date-only bounds, UTC output)
curl -s -H "Authorization: Bearer <YOUR_V2_BEARER_TOKEN>" \
  "http://127.0.0.1:8002/api/v2/camera/observations?observed_at_from=2026-10-20&observed_at_to=2026-10-26&page=1&page_size=20"
```

---

## 23. Automated Regression and Integration Testing

### Offline unit & v1 regression tests (no DB required; opt-in live suites skip cleanly)
```powershell
docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 `
  -v "${PWD}/tests:/tests:ro" `
  camera-query-api:step05d-test `
  python -B -m unittest discover -s /tests -p "test_camera_query_api_*.py" -v
```

### Opt-in live HTTP integration tests (deferred full acceptance to STEP-14)
```powershell
docker run --rm --network container:synthetic-camera-schema-test `
  -e PYTHONDONTWRITEBYTECODE=1 `
  -e RUN_CAMERA_V2_INTEGRATION_TESTS=1 `
  -e CAMERA_TEST_API_URL=http://127.0.0.1:8002 `
  -e CAMERA_TEST_V1_API_KEY="<V1_API_KEY>" `
  -e CAMERA_TEST_V2_BEARER_TOKEN="<V2_BEARER_TOKEN>" `
  -v "${PWD}/tests:/tests:ro" `
  camera-query-api:step05d-test `
  python -B -m unittest discover -s /tests -p "test_camera_query_api_v2_integration.py" -v
```

---

## 24. Full Data-Parity Verification Instructions (Deferred to STEP-14)

Reusable opt-in acceptance script: [`tests/test_camera_query_api_v2_acceptance.py`](../tests/test_camera_query_api_v2_acceptance.py) (`RUN_CAMERA_V2_ACCEPTANCE_TESTS=1`).

- Paginates `GET /api/v2/camera/observations?observed_at_from=2026-10-20&observed_at_to=2026-10-26&page=1..500&page_size=100` plus empty page `501`.
- Compares every record and all 21 fields (`1,050,000` field comparisons) against an independently executed PostgreSQL query with UTC bounds `[2026-10-19T17:00:00Z, 2026-10-26T17:00:00Z)`.
- Full parity execution, real PostgreSQL failure injection, and 1,000,000-row index benchmarking are deferred to **STEP-14**.

---

## 25. Known Limitations and Deployment Status

- **Deployment status:** `IMPLEMENTATION_COMPLETE` (isolated verification only). **Not integrated into production** and **not wired into root `docker-compose.yml`**.
- **Node Gateway not implemented yet:** Do not expose `camera-query-api` directly to external consumers (`OUT`); external routing, TLS termination, and gateway policies will be added in later steps (`STEP-08` / `STEP-09`).
- **Deep `OFFSET` performance limitations:** Offset pagination (`LIMIT ... OFFSET ...`) degrades linearly at very large offsets; keyset/cursor pagination is outside the current STEP-05 contract.
- **Multi-request pagination stability:** Separate HTTP requests use separate snapshots and assume stable source data.
- **Automatic schema initialization (STEP-07):** Schema, index, and read-only role bootstrap is provided by the one-shot `schema-initializer` service in [`docker-compose.query.yml`](../docker-compose.query.yml) (see [`docs/SCHEMA_INITIALIZATION.md`](SCHEMA_INITIALIZATION.md)); `camera-query-api` remains strictly read-only and never loads CSV data.
- **Standardized contract reference:** See [`docs/API_STANDARD.md`](API_STANDARD.md) for the cross-service BHXH + Camera v2 API standard and proposed Node Gateway route mapping.
- **Deferred testing (STEP-14):** Exhaustive side-by-side v1 comparison, full 50,000-row API/SQL parity, real PostgreSQL failure injection (`PoolTimeout`, `QueryCanceled`), and 1,000,000-row index performance benchmarking are deferred to **STEP-14**.
