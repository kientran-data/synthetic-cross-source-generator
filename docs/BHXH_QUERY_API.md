---
title: BHXH Query API Specification & Operations Guide
status: current
last_verified: 2026-12-09
scope: STEP-04 (Isolated Service — Pre-Node Gateway)
---

# BHXH Query API (`services/bhxh_query_api/`)

Read-only FastAPI microservice exposing paginated, filtered access to synthetic Vietnamese Social Insurance (`BHXH`) participation records stored in PostgreSQL 17 (`public.social_insurance`).

> [!IMPORTANT]
> This service is currently verified in an **isolated test environment only** (`STEP-04D`). It is **not deployed to production**, **not integrated into the root `docker-compose.yml`**, and **must not be exposed directly to external consumers** until the Node Gateway is implemented in a subsequent phase.

---

## 1. Service Purpose

`bhxh-query-api` provides a deterministic, authenticated, read-only HTTP interface over the synthetic BHXH operational source dataset (`output/sources/src_social_insurance.csv` loaded into `public.social_insurance`), enforcing:

- Strict Ground Truth isolation (only the 26 operational source columns are returned).
- Leading-zero preservation for numeric identifiers (`TEXT`) and exact two-decimal string serialization for VND salaries.
- Fail-closed static Bearer Token authentication on business queries.
- Single-request transactional consistency (`REPEATABLE READ, READ ONLY`) between `total_records` and returned page rows.

---

## 2. Current Architecture

```mermaid
flowchart LR
    Client["Authorized Consumer / Test Client"] -->|"HTTP GET /api/v1/bhxh\nAuthorization: Bearer <token>"| API["BHXH Query API\n(FastAPI + Uvicorn, :8005, non-root)"]
    API -->|"auth.py: hmac.compare_digest()"| Auth["Bearer Auth Gate"]
    Auth -->|"schemas.py: Strict Param Validation"| Val["Query Validator"]
    Val -->|"queries.py + database.py\nConnectionPool (min=2, max=10)"| PG["PostgreSQL 17\npublic.social_insurance\n(Read-only role)"]
```

- **Runtime stack:** Python 3.13, FastAPI `0.115.12`, Uvicorn `0.34.0` (`--workers 1 --no-access-log`), Psycopg `3.2.6` (`psycopg[binary]`), `psycopg-pool==3.3.4`.
- **Module layout (`services/bhxh_query_api/`):**
  - `config.py` — Immutable environment configuration and secret masking.
  - `database.py` — Synchronous `ConnectionPool`, `REPEATABLE READ, READ ONLY` transaction context manager, and Psycopg/SQLSTATE error classification.
  - `queries.py` — Explicit 26-column allowlist, static parameterized SQL construction, and `offset >= total_records` skip-SELECT optimization.
  - `auth.py` — Fail-closed static Bearer Token dependency (`HTTPBearer` + `hmac.compare_digest()`).
  - `schemas.py` — Strict query parameter validation and Pydantic v2 response models (`extra="forbid"`).
  - `main.py` — Application factory (`create_app()`), non-blocking `lifespan` (`asyncio.to_thread`), and HTTP endpoints.

---

## 3. Source Table and Data Contract

- **DDL script:** [`database/init/001_social_insurance.sql`](../database/init/001_social_insurance.sql)
- **Table:** `public.social_insurance` (`26` `NOT NULL` columns, zero Ground Truth columns)
- **Composite Primary Key:** `(insurance_number, insurance_start_date, employer_tax_token)`
- **Secondary Indexes:**
  - `idx_social_insurance_start_date`: `(insurance_start_date DESC, insurance_number ASC, employer_tax_token ASC)`
  - `idx_social_insurance_province_date`: `(residence_province, insurance_start_date DESC, insurance_number ASC, employer_tax_token ASC)`
- **Baseline test dataset:** `42,099` participation episodes (`35,000` distinct `insurance_number` / `identity_document_number`, `34` provinces, `insurance_start_date` spanning `2010-01-01` through `2026-09-26`).

---

## 4. Application Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/live` | None | Liveness probe; never queries PostgreSQL |
| `GET` | `/health` | None | Readiness probe; runs `SELECT 1` and `SELECT insurance_number FROM public.social_insurance LIMIT 0` |
| `GET` | `/api/v1/bhxh` | **Bearer Token** | Paginated, filtered read-only query against `public.social_insurance` |

### `GET /live`
- **HTTP `200`:** `{"status": "ok", "service": "bhxh-query-api"}`

### `GET /health`
- **HTTP `200` (healthy):** `{"status": "ok", "database": "connected", "schema": "ready"}`
- **HTTP `503` (DB unreachable):** `{"status": "unavailable", "database": "unavailable", "schema": "unknown"}`
- **HTTP `503` (DB connected, table missing/inaccessible):** `{"status": "unavailable", "database": "connected", "schema": "unavailable"}`

---

## 5. Bearer Token Authentication

- Protected endpoint: `GET /api/v1/bhxh` (`GET /live` and `GET /health` remain unauthenticated).
- Header format: `Authorization: Bearer <token>`
  - Scheme matching is **case-insensitive** (`Bearer`, `bearer`, `BEARER`).
  - Token matching is **case-sensitive**, constant-time via `hmac.compare_digest()`.
  - Tokens must satisfy RFC 6750 ASCII syntax (`^[A-Za-z0-9\-._~+/]+=*$`) and minimum length `32`.
- **Fail-closed behavior:**
  - Missing or invalid `BHXH_API_BEARER_TOKEN` aborts application startup cleanly.
  - Missing, malformed, non-ASCII, duplicate `Authorization` headers, unsupported schemes (`Basic`, `Digest`), URL query-string tokens, or `X-API-Key` headers are rejected with `HTTP 401`, `WWW-Authenticate: Bearer`, and `UNAUTHORIZED` **before** parameter validation or business SQL execution.

---

## 6. Required Environment Variables

The service **does not** load `.env` implicitly. Pass all configuration explicitly via environment variables:

| Variable | Required / Default | Validation Rules |
|---|---|---|
| `POSTGRES_HOST` | Required | Non-empty hostname or IP |
| `POSTGRES_PORT` | `5432` | Integer `1..65535` |
| `POSTGRES_DB` | Required | Non-empty database name |
| `POSTGRES_USER` | Required | Non-empty read-only DB role (never use superuser) |
| `POSTGRES_PASSWORD` | Required | Non-empty; masked in `repr`, excluded from logs and responses |
| `BHXH_API_BEARER_TOKEN` | Required | `>= 32` chars, valid ASCII Bearer token syntax (`[A-Za-z0-9\-._~+/]+=*`), no whitespace/control/Unicode chars; masked in `repr` and logs |
| `DB_POOL_MIN_SIZE` | `2` | Integer `>= 1` |
| `DB_POOL_MAX_SIZE` | `10` | Integer `>= DB_POOL_MIN_SIZE` |
| `DB_POOL_TIMEOUT` | `5` | Positive finite seconds |
| `DB_CONNECT_TIMEOUT` | `5` | Integer seconds `>= 1` |
| `DB_STATEMENT_TIMEOUT_MS` | `5000` | Integer milliseconds `>= 1` |
| `LOG_LEVEL` | `INFO` | `CRITICAL`, `ERROR`, `WARNING`, `INFO`, or `DEBUG` |

---

## 7. Date Filtering Semantics

- Optional query parameters: `from_date`, `to_date` (exact ASCII format `YYYY-MM-DD`).
- Mapped directly to PostgreSQL `DATE` column **`insurance_start_date`**:
  - `from_date` only: `insurance_start_date >= %s`
  - `to_date` only: `insurance_start_date <= %s`
  - Both provided: inclusive boundaries (`from_date <= to_date`; equal dates allowed).
- **Important semantic note:** `insurance_start_date` represents the **start date of an insurance participation episode**, **not** a source update timestamp (`source_updated_at`).
- No implicit timezone conversion is performed. Datetime strings, non-ISO formats, empty values, invalid calendar dates, and Unicode digits are rejected (`422 VALIDATION_ERROR`). Reversed ranges (`from_date > to_date`) return `422 INVALID_DATE_RANGE`.

---

## 8. Province Filtering Semantics

- Optional query parameter: `province` (trimmed, `1..128` characters, Vietnamese Unicode preserved, control characters and NUL bytes rejected).
- Mapped directly to indexed column **`residence_province`** via exact equality (`residence_province = %s`) — no `LIKE`, `ILIKE`, or `LOWER()`.
- Unknown province values return `HTTP 200` with `total_records: 0`, `total_pages: 0`, `has_next: false`, `data: []`.
- **Known upstream data note:** In the synthetic dataset, `1,246` rows store `"Thành phố Đồng Nai"` in `residence_province` while `residence_province_new` stores `"Tỉnh Đồng Nai"`. The API preserves the source data verbatim without silent remapping.

---

## 9. Pagination and `total_records`

- At least one of `from_date`, `to_date`, or `province` is **required** (otherwise `400 FILTER_REQUIRED`).
- Unknown or duplicate scalar query parameters are rejected (`422 VALIDATION_ERROR`).
- One-based pagination:
  - `page`: ASCII integer `>= 1` (default `1`, max 19 digits; rejects PostgreSQL `BIGINT` offset overflow).
  - `page_size`: ASCII integer `1..100` (default `50`).
  - `offset = (page - 1) * page_size`
- Deterministic ordering: `ORDER BY insurance_start_date DESC, insurance_number ASC, employer_tax_token ASC`.
- **Out-of-range OFFSET optimization:** `COUNT(*)` executes first inside the transaction; when `offset >= total_records`, the data `SELECT` is skipped immediately and `HTTP 200` is returned with `count: 0`, `data: []`, preserving the requested `page` and `page_size`.
- Formulas:
  - `total_pages = (total_records + page_size - 1) // page_size` (`0` when `total_records == 0`)
  - `count = len(data)`
  - `has_next = page < total_pages`

---

## 10. Response Fields

### Envelope (`BHXHQueryResponse`)
| Field | Type | Description |
|---|---|---|
| `page` | `integer` | Requested 1-based page number |
| `page_size` | `integer` | Requested page size (`1..100`) |
| `count` | `integer` | Number of records returned in `data` |
| `total_records` | `integer` | Total matching records for the active filter |
| `total_pages` | `integer` | Total pages (`0` if `total_records == 0`) |
| `has_next` | `boolean` | `true` if `page < total_pages` |
| `data` | `array[SocialInsuranceRecord]` | Ordered list of exact 26-field source records |

### Record (`SocialInsuranceRecord` — 26 Fields)
All identifier fields are JSON `string` values preserving leading zeros; dates are ISO `YYYY-MM-DD` strings (`format: date`); `insurance_salary` is an exact two-decimal `string` (`^\d+\.\d{2}$`, never binary float):

1. `insurance_start_date` (`string`, `date`)
2. `medical_facility_code` (`string`)
3. `initial_care_facility` (`string`)
4. `insurance_agency_name` (`string`)
5. `full_name` (`string`)
6. `date_of_birth` (`string`, `date`)
7. `gender` (`string`)
8. `insurance_number` (`string`)
9. `health_insurance_number` (`string`)
10. `ethnicity` (`string`)
11. `residence_commune` (`string`)
12. `residence_province` (`string`)
13. `residence_commune_old` (`string`)
14. `residence_district_old` (`string`)
15. `residence_province_old` (`string`)
16. `residence_commune_new` (`string`)
17. `residence_province_new` (`string`)
18. `residence_address_old` (`string`)
19. `residence_address_new` (`string`)
20. `identity_document_number` (`string`)
21. `identity_document_type` (`string`)
22. `nationality` (`string`)
23. `insurance_salary` (`string`, exact 2-decimal VND)
24. `occupation` (`string`)
25. `employer_name` (`string`)
26. `employer_tax_token` (`string`)

---

## 11. Error Codes and HTTP Status Codes

Business errors use a sanitized envelope (`{"detail": {"code": "<CODE>", "message": "<MESSAGE>"}}`) that never echoes arbitrary untrusted input, SQL text, stack traces, or credentials:

| Condition | HTTP Status | Error Code |
|---|---:|---|
| Missing, malformed, duplicate, or invalid Bearer token | `401` | `UNAUTHORIZED` |
| No filter (`from_date`, `to_date`, `province`) provided | `400` | `FILTER_REQUIRED` |
| Invalid date/province/pagination, unknown or duplicate params, overflow | `422` | `VALIDATION_ERROR` |
| `from_date > to_date` | `422` | `INVALID_DATE_RANGE` |
| PostgreSQL unreachable or pool closed | `503` | `DATABASE_UNAVAILABLE` |
| Pool acquisition timeout (`PoolTimeout`) | `503` | `DATABASE_BUSY` |
| PostgreSQL statement timeout (`QueryCanceled` / `57014`) | `503` | `QUERY_TIMEOUT` |
| Unexpected internal or SQL programming error | `500` | `INTERNAL_ERROR` |

---

## 12. Example Requests (Placeholders Only)

```bash
# Liveness
curl -s http://127.0.0.1:8005/live

# Readiness
curl -s http://127.0.0.1:8005/health

# Combined province + date-range query (paginated)
curl -s -G "http://127.0.0.1:8005/api/v1/bhxh" \
  -H "Authorization: Bearer <BHXH_API_BEARER_TOKEN>" \
  --data-urlencode "province=Thành phố Hồ Chí Minh" \
  --data-urlencode "from_date=2025-01-01" \
  --data-urlencode "to_date=2026-09-30" \
  --data-urlencode "page=1" \
  --data-urlencode "page_size=50"
```

---

## 13. Example Responses (Fabricated Illustrative Data)

### HTTP `200` Success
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
      "insurance_start_date": "2025-06-15",
      "medical_facility_code": "79001",
      "initial_care_facility": "Bệnh viện Mẫu Thành phố",
      "insurance_agency_name": "Cơ quan BHXH Thành phố Hồ Chí Minh",
      "full_name": "Nguyễn Văn Mẫu",
      "date_of_birth": "1990-02-14",
      "gender": "Nam",
      "insurance_number": "0012345678",
      "health_insurance_number": "0012345678",
      "ethnicity": "Kinh",
      "residence_commune": "Phường Bến Nghé",
      "residence_province": "Thành phố Hồ Chí Minh",
      "residence_commune_old": "Phường Bến Nghé",
      "residence_district_old": "Quận 1",
      "residence_province_old": "Thành phố Hồ Chí Minh",
      "residence_commune_new": "Phường Bến Nghé",
      "residence_province_new": "Thành phố Hồ Chí Minh",
      "residence_address_old": "10 Đường Mẫu, Phường Bến Nghé, Quận 1, Thành phố Hồ Chí Minh",
      "residence_address_new": "10 Đường Mẫu, Phường Bến Nghé, Thành phố Hồ Chí Minh",
      "identity_document_number": "079090001234",
      "identity_document_type": "CCCD",
      "nationality": "Việt Nam",
      "insurance_salary": "15000000.00",
      "occupation": "Kỹ sư phần mềm",
      "employer_name": "Công ty TNHH Mẫu",
      "employer_tax_token": "0102030405"
    }
  ]
}
```

### HTTP `422` Validation Error
```json
{
  "detail": {
    "code": "INVALID_DATE_RANGE",
    "message": "from_date must be less than or equal to to_date"
  }
}
```

---

## 14. Swagger & OpenAPI Endpoints

When running inside an isolated environment:
- OpenAPI JSON: `GET /openapi.json`
- Swagger UI: `GET /docs`
- ReDoc: `GET /redoc`

---

## 15. Docker Build Instructions

```bash
docker build -t bhxh-query-api:step04d-test services/bhxh_query_api
```

Image properties: `python:3.13-slim`, non-root user `appuser` (`uid=10001`), `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1`, internal port `8005`, Uvicorn `--workers 1 --no-access-log`.

---

## 16. Isolated Runtime Testing Instructions

Share only the isolated database's network namespace (`--network none`, no published host ports, never attach to `synthetic-cross-source-generator_default`):

```bash
docker run -d --name synthetic-bhxh-api-test \
  --network container:synthetic-bhxh-schema-test \
  -e POSTGRES_HOST=127.0.0.1 \
  -e POSTGRES_PORT=5432 \
  -e POSTGRES_DB=postgres \
  -e POSTGRES_USER=bhxh_query_ro \
  -e POSTGRES_PASSWORD="<READONLY_DB_PASSWORD>" \
  -e BHXH_API_BEARER_TOKEN="<BEARER_TOKEN_MIN_32_ASCII>" \
  bhxh-query-api:step04d-test
```

If another container is already bound to port `8005` inside the shared namespace (e.g., `synthetic-bhxh-api-manual`), override the command with an alternate temporary port such as `--port 8006`:

```bash
docker run -d --name synthetic-bhxh-api-04d-test \
  --network container:synthetic-bhxh-schema-test \
  -e POSTGRES_HOST=127.0.0.1 -e POSTGRES_PORT=5432 -e POSTGRES_DB=postgres \
  -e POSTGRES_USER="<TEMP_RO_USER>" -e POSTGRES_PASSWORD="<TEMP_RO_PASSWORD>" \
  -e BHXH_API_BEARER_TOKEN="<TEMP_BEARER_TOKEN>" \
  bhxh-query-api:step04d-test \
  uvicorn main:app --host 0.0.0.0 --port 8006 --workers 1 --no-access-log
```

---

## 17. Manual API Testing Instructions

Execute read-only checks from inside the isolated API container (no host port exposure required):

```bash
docker exec synthetic-bhxh-api-test python -B -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8005/health').read().decode())"
```

---

## 18. Automated Test Execution Instructions

```bash
# 1. Foundation unit tests (no network / no DB required)
docker run --rm --network none -e PYTHONPATH=/app \
  -v "${PWD}/tests/test_bhxh_query_api_foundation.py:/tmp/test_bhxh_query_api_foundation.py:ro" \
  bhxh-query-api:step04d-test python -B /tmp/test_bhxh_query_api_foundation.py

# 2. Functional, authentication & hardening unit tests (no network / no DB required)
docker run --rm --network none -e PYTHONPATH=/app \
  -v "${PWD}/tests/test_bhxh_query_api.py:/tmp/test_bhxh_query_api.py:ro" \
  bhxh-query-api:step04d-test python -B /tmp/test_bhxh_query_api.py

# 3. Persistent opt-in HTTP integration suite against an isolated running API container
docker run --rm --network container:synthetic-bhxh-schema-test \
  -e RUN_BHXH_INTEGRATION_TESTS=1 \
  -e BHXH_TEST_API_URL=http://127.0.0.1:8006 \
  -e BHXH_TEST_BEARER_TOKEN="<TEMP_BEARER_TOKEN>" \
  -v "${PWD}/tests/test_bhxh_query_api_integration.py:/tmp/test_bhxh_query_api_integration.py:ro" \
  bhxh-query-api:step04d-test python -B /tmp/test_bhxh_query_api_integration.py
```

---

## 19. Transaction Consistency Guarantees

- Each `GET /api/v1/bhxh` request executes `COUNT(*)` and `SELECT` on the **same pooled connection** inside a single `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY` transaction.
- **Scope:** Consistency between `total_records`, `total_pages`, `has_next`, and `data` is guaranteed **within a single HTTP request only**.
- **Cross-request caveat:** Paginating across multiple HTTP requests assumes the underlying dataset is stable; concurrent inserts or deletes between page requests can cause row shifts across pages.

---

## 20. Known Limitations

1. **Episode start date vs. update timestamp:** `insurance_start_date` is the episode start date, not an operational `source_updated_at` watermark.
2. **Exact province matching:** Filtering matches `residence_province` verbatim; the known upstream `"Thành phố Đồng Nai"` vs. `"Tỉnh Đồng Nai"` inconsistency (`1,246` rows) is preserved without remapping.
3. **Deep OFFSET pagination:** While out-of-range offsets (`offset >= total_records`) skip the `SELECT` query, deep pages within a large matching set still incur PostgreSQL `OFFSET` scan cost and remain a performance limitation to benchmark in `STEP-14`.
4. **Cross-request snapshot stability:** `REPEATABLE READ` guarantees single-request consistency only; multi-page iteration assumes stable data.
5. **No direct external exposure:** This service must not be exposed directly to external consumers (`OUT`) until the Node Gateway is implemented.
6. **Not production-ready:** Not yet integrated into `docker-compose.yml` or hardened with TLS/rate-limiting/gateway routing.
7. **No automatic data loading:** Loading `src_social_insurance.csv` into PostgreSQL is handled externally.
8. **Automatic schema initialization (STEP-07):** Schema, index, and read-only role bootstrap is provided by the one-shot `schema-initializer` service in [`docker-compose.query.yml`](../docker-compose.query.yml) (see [`docs/SCHEMA_INITIALIZATION.md`](SCHEMA_INITIALIZATION.md)); `bhxh-query-api` itself remains strictly read-only.
