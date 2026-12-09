---
title: Automatic PostgreSQL Schema Initialization Guide
status: current
last_verified: 2026-12-09
scope: STEP-07 (One-Shot Schema Initializer + Compose Query Stack)
---

# Automatic PostgreSQL Schema Initialization (`services/schema_initializer/`)

This guide describes the automatic, non-destructive, idempotent PostgreSQL 17 schema, index, and least-privilege role initialization workflow for **BHXH Query API** and **Camera Query API v2**.

> [!IMPORTANT]
> - **Automatic data loading is DISABLED by design.** The initializer creates tables, indexes, and least-privilege read-only roles only; operators load CSV source datasets separately after startup.
> - **Runtime verification status:** Implementation and static configuration are complete (`STEP-07`); comprehensive runtime, multi-service integration, and performance verification are deferred to **STEP-14**.
> - **Do not** run `docker-compose.query.yml` against a populated production-like main database without explicit operator review of index-locking impact and secrets.

---

## 1. Startup Architecture

```mermaid
flowchart TD
    PG["postgres (postgres:17)\nvolume: postgres_data\ncondition: service_healthy"] --> INIT["schema-initializer (one-shot, restart: 'no')\n1. Advisory lock (key 7070701001)\n2. Table DDL (001 + 002)\n3. Catalog schema validation\n4. Index migration (002_camera_query_indexes)\n5. Index definition validation\n6. Role setup & privilege audit\ncondition: service_completed_successfully"]
    INIT --> BHXH["bhxh-query-api (:8005, internal expose only)\nDB user: bhxh_query_ro"]
    INIT --> CAM["camera-query-api (:8002, v1 preserved + v2 enabled)\nv2 DB user: camera_query_ro"]
```

- **Reuse of existing PostgreSQL:** `docker-compose.query.yml` reuses the existing `postgres` service and `postgres_data` volume from [`docker-compose.yml`](../docker-compose.yml). No second permanent PostgreSQL container or volume is introduced.
- **Preservation of legacy services:** `vehicle-api`, `camera-publisher`, `camera-webhook-api`, optional `mongodb` (`COMPOSE_PROFILES=mongo`), and legacy Camera v1 (`X-API-Key`) remain intact.

---

## 2. One-Shot Initializer Design

Location: [`services/schema_initializer/`](../services/schema_initializer/)

- **Runtime:** Python `3.13-slim`, `psycopg[binary]==3.2.6`, non-root container user `appuser` (UID `10001`).
- **Process model:** One-shot CLI (`restart: "no"`), **not** an HTTP server. Exits `0` on success, `2` on configuration error, `1` on schema/index/privilege/runtime failure.
- **Explicit trusted SQL artifact allowlist** (copied explicitly into `/app/sql` at Docker build time; never scans arbitrary SQL files):
  1. [`database/init/001_social_insurance.sql`](../database/init/001_social_insurance.sql)
  2. [`database/init/002_camera_observations.sql`](../database/init/002_camera_observations.sql)
  3. [`database/migrations/002_camera_query_indexes.sql`](../database/migrations/002_camera_query_indexes.sql)
- **Transaction boundary safety:** Connects with `autocommit=True` so existing SQL files containing `BEGIN;` ... `COMMIT;` execute atomically without nested-transaction conflicts, while Python role/grant steps use explicit `with conn.transaction():` blocks.
- **Concurrency protection:** Acquires PostgreSQL session advisory lock `pg_advisory_lock(7070701001)` before running DDL and releases it in `finally`.
- **Bounded retries & timeouts:** Retries PostgreSQL connectivity up to `SCHEMA_INIT_MAX_RETRIES` (default `20`, delay `2.0s`), with `connect_timeout=5s`, `lock_timeout=30000ms`, and `statement_timeout=300000ms`.

---

## 3. Required Tables and Indexes

### `public.social_insurance` (BHXH — 26 columns, zero Ground Truth)
- **DDL:** [`database/init/001_social_insurance.sql`](../database/init/001_social_insurance.sql)
- **Primary Key:** `social_insurance_pkey` on `(insurance_number, insurance_start_date, employer_tax_token)`
- **Secondary Indexes:**
  1. `idx_social_insurance_start_date` — `(insurance_start_date DESC, insurance_number ASC, employer_tax_token ASC)`
  2. `idx_social_insurance_province_date` — `(residence_province, insurance_start_date DESC, insurance_number ASC, employer_tax_token ASC)`

### `public.camera_observations` (Camera — 21 columns, zero Ground Truth)
- **Table & Base Indexes DDL:** [`database/init/002_camera_observations.sql`](../database/init/002_camera_observations.sql)
- **Additional v2 Query Indexes DDL:** [`database/migrations/002_camera_query_indexes.sql`](../database/migrations/002_camera_query_indexes.sql) *(reused, not duplicated)*
- **Primary Key:** `camera_observations_pkey` on `(observation_id)`
- **Secondary Indexes (4 total):**
  1. `idx_camera_observations_camera_observed` — `(camera_id, observed_at DESC, observation_id ASC)` *(legacy v1 & v2)*
  2. `idx_camera_observations_source_updated` — `(source_updated_at ASC, observation_id ASC)` *(preserved for `camera-publisher`)*
  3. `idx_camera_observations_road_observed` — `(road_name, observed_at DESC, observation_id ASC)` *(v2 road + time)*
  4. `idx_camera_observations_observed` — `(observed_at DESC, observation_id ASC)` *(v2 time-range)*

> [!NOTE]
> The initializer validates **actual index definitions** via `pg_index` (`amname='btree'`, `indisvalid`, `indisready`, non-partial, exact key columns and `ASC`/`DESC` order), not merely index names. Valid existing indexes are never dropped or rebuilt.

---

## 4. Database Roles and Permissions

| Role | Purpose | Privileges | Prohibited Attributes / Grants |
|---|---|---|---|
| Admin (`SCHEMA_INIT_DB_USER` / `POSTGRES_USER`) | Bootstrap tables, indexes, roles; used exclusively by `schema-initializer` (never passed to BHXH API or Camera v2 pool) | Table owner / `CREATEROLE` | Not used by BHXH API or Camera v2 connection pool |
| Data Loader (Admin or dedicated loader role) | Manual client-side `COPY ... FROM STDIN` or notebook loaders | `CONNECT`, `USAGE` on `public`, `INSERT`/`SELECT` on target source table | Never requires server filesystem privileges (`pg_read_server_files` / `SUPERUSER`) for client-side `COPY FROM STDIN` |
| `bhxh_query_ro` | BHXH Query API runtime pool | `CONNECT` on DB, `USAGE` on `public`, `SELECT` on `public.social_insurance` only | `SUPERUSER`, `CREATEDB`, `CREATEROLE`, `REPLICATION`, `BYPASSRLS`, table ownership, `INSERT`/`UPDATE`/`DELETE`/`TRUNCATE`/`REFERENCES`/`TRIGGER`, `CREATE` on DB/schema, any access to `camera_observations`, unexpected parent roles |
| `camera_query_ro` | Camera Query API v2 runtime pool | `CONNECT` on DB, `USAGE` on `public`, `SELECT` on `public.camera_observations` only | Same prohibited set; zero access to `social_insurance` |

- **Effective privilege audit:** The initializer checks `pg_roles`, `pg_auth_members`, `pg_tables.tableowner`, `has_database_privilege`, `has_schema_privilege`, and `has_table_privilege` (which evaluate inherited memberships and `PUBLIC` grants). If an existing role has unexpected elevated privileges, initialization aborts nonzero without blindly altering that account.
- **No automatic password rotation:** Existing reader role passwords are **never** overwritten automatically on startup.

---

## 5. Environment Variables

Template: [`.env.example`](../.env.example). Variables below are required **only** when running with `docker-compose.query.yml` (legacy `docker compose up -d` is unaffected):

| Variable | Default / Requirement | Purpose |
|---|---|---|
| `SCHEMA_INIT_DB_HOST` | `postgres` | Target PostgreSQL host for initializer |
| `SCHEMA_INIT_DB_PORT` | `5432` | Target PostgreSQL port |
| `SCHEMA_INIT_DB_NAME` | `${POSTGRES_DB}` | Target database name |
| `SCHEMA_INIT_DB_USER` | `${POSTGRES_USER}` | Administrative role for DDL & role bootstrap |
| `SCHEMA_INIT_DB_PASSWORD` | `${POSTGRES_PASSWORD}` | Administrative password (fail-closed) |
| `BHXH_DB_READER_USER` | `bhxh_query_ro` | Read-only PostgreSQL role for BHXH API |
| `BHXH_DB_READER_PASSWORD` | Required (`>= 12` chars) | Password for `bhxh_query_ro` (fail-closed) |
| `CAMERA_DB_READER_USER` | `camera_query_ro` | Read-only PostgreSQL role for Camera v2 |
| `CAMERA_DB_READER_PASSWORD` | Required (`>= 12` chars) | Password for `camera_query_ro` (fail-closed) |
| `BHXH_API_BEARER_TOKEN` | Required (`>= 32` ASCII) | Static Bearer Token for `bhxh-query-api` |
| `CAMERA_QUERY_V2_BEARER_TOKEN` | Required (`>= 32` ASCII) | Static Bearer Token for Camera v2 |
| `SCHEMA_INIT_MAX_RETRIES` | `20` | Bounded DB connection retries |
| `SCHEMA_INIT_RETRY_DELAY_SECONDS` | `2.0` | Delay between connection retries (seconds) |
| `SCHEMA_INIT_CONNECT_TIMEOUT` | `5` | TCP connect timeout (seconds) |
| `SCHEMA_INIT_LOCK_TIMEOUT_MS` | `30000` | PostgreSQL `lock_timeout` (ms) |
| `SCHEMA_INIT_STATEMENT_TIMEOUT_MS` | `300000` | PostgreSQL `statement_timeout` (ms) |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`CRITICAL`..`DEBUG`) |

---

## 6. Compose Startup Command

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.query.yml \
  up -d
```

Startup order enforced by Docker Compose `depends_on`:
1. `postgres` reaches `service_healthy`.
2. `schema-initializer` runs once and exits `0` (`service_completed_successfully`).
3. `bhxh-query-api` and `camera-query-api` start and run readiness health checks (`/health` and `/api/v2/camera/health`).

---

## 7. Empty Database vs. Existing Populated Database Behavior

- **Empty database (fresh recipient deployment):**
  - Creates both tables, all approved indexes, and both read-only roles cleanly.
  - Both APIs pass readiness checks (`/health` and `/api/v2/camera/health` → `HTTP 200`, `schema: "ready"`).
  - Valid filtered API queries against empty tables return `HTTP 200` with `count: 0`, `total_records: 0`, `total_pages: 0`, `has_next: false`, `data: []`.
- **Existing populated database:**
  - `CREATE TABLE IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS` preserve all existing rows untouched.
  - Catalog validation verifies columns, types, nullability, PK, and absence of Ground Truth columns before applying any missing indexes.
  - **Locking & resource cost note:** Creating a missing non-concurrent B-tree index (`CREATE INDEX IF NOT EXISTS`) on a large populated table (e.g., 1,000,000 rows in `public.camera_observations`) acquires a `SHARE` lock (allowing reads, blocking writes) for the duration of the index build and consumes CPU/I/O/memory (`maintenance_work_mem`). Run during a maintenance window when applying missing indexes to a populated database.

---

## 8. Idempotency & Schema Mismatch Handling

- **Idempotent re-runs:** Running `schema-initializer` repeatedly against a compatible database makes zero destructive changes, skips existing tables/indexes/roles, re-verifies all metadata and effective privileges, and exits `0`.
- **Incompatible schema handling:** If an existing table has missing/extra columns, wrong column types, forbidden Ground Truth columns, mismatched primary keys, invalid index definitions, or an over-privileged reader role:
  - Initialization stops immediately and exits with code `1`.
  - Logs a sanitized summary of the exact structural or privilege mismatch (no row data or credentials).
  - Never executes `DROP TABLE`, `TRUNCATE`, `DELETE`, or `ALTER TABLE`.
  - Dependent API containers (`bhxh-query-api`, `camera-query-api`) are prevented from starting until the operator explicitly resolves the mismatch.

---

## 9. Manual Operator Workflow (Including Manual Data Loading)

Automatic CSV import is **intentionally disabled**. Recipients follow this explicit workflow:

1. **Configure `.env`:** Copy `.env.example` to `.env` and populate all required PostgreSQL credentials, `BHXH_DB_READER_PASSWORD`, `CAMERA_DB_READER_PASSWORD`, `BHXH_API_BEARER_TOKEN`, and `CAMERA_QUERY_V2_BEARER_TOKEN`.
2. **Start the Compose query stack:**
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.query.yml up -d
   ```
3. **Wait for PostgreSQL and the one-shot initializer:**
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.query.yml ps -a
   docker logs schema-initializer
   ```
   Confirm `schema-initializer` exited with status `0`.
4. **Confirm APIs are ready:**
   - BHXH readiness (internal): `GET http://bhxh-query-api:8005/health` → `{"status":"ok","database":"connected","schema":"ready"}`
   - Camera v2 readiness: `GET http://127.0.0.1:8002/api/v2/camera/health` → `{"status":"ok","database":"connected","schema":"ready"}`
   - Liveness: `GET /live` on both services → `HTTP 200`.
5. **Manually load source CSV data (client-side `COPY FROM STDIN`):**
   - **BHXH (`output/sources/src_social_insurance.csv`):** Use `psql` with administrative or loader credentials (only `INSERT` + `SELECT` on `public.social_insurance` required; no server filesystem access needed):
     ```bash
     psql -h 127.0.0.1 -p 5432 -U <LOADER_USER> -d synthetic_db -v ON_ERROR_STOP=1 -c "\copy public.social_insurance (insurance_start_date, medical_facility_code, initial_care_facility, insurance_agency_name, full_name, date_of_birth, gender, insurance_number, health_insurance_number, ethnicity, residence_commune, residence_province, residence_commune_old, residence_district_old, residence_province_old, residence_commune_new, residence_province_new, residence_address_old, residence_address_new, identity_document_number, identity_document_type, nationality, insurance_salary, occupation, employer_name, employer_tax_token) FROM 'output/sources/src_social_insurance.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')"
     ```
   - **Camera (`output/sources/src_camera_observation.csv`):** Run [`database/loaders/load_camera_observation.ipynb`](../database/loaders/load_camera_observation.ipynb) or `psql` `\copy` inside a transaction with `SET LOCAL DateStyle TO 'ISO, DMY'; SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh';`.
6. **Query the loaded data immediately (no API restart required):**
   Both `bhxh-query-api` and `camera-query-api` read newly committed rows immediately on subsequent requests.

---

## 10. Explicit Rerun, Credential Rotation, Failure Recovery & Volume Protection

### Explicitly Rerunning Initialization
Docker Compose does **not** always rerun an already-completed one-shot container (`restart: "no"`) on `docker restart` or container restarts. After SQL artifact updates, role changes, or schema repairs, rerun explicitly:

```bash
docker compose -f docker-compose.yml -f docker-compose.query.yml up --force-recreate --build schema-initializer
```

### Rotating Reader Role Passwords Explicitly
Because `schema-initializer` never rotates existing role passwords automatically, rotate manually:
1. Update the role password in PostgreSQL as administrator:
   ```sql
   ALTER ROLE bhxh_query_ro WITH PASSWORD '<NEW_STRONG_PASSWORD>';
   ```
2. Update `BHXH_DB_READER_PASSWORD` (or `CAMERA_DB_READER_PASSWORD`) in `.env`.
3. Recreate only the affected API container:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.query.yml up -d --force-recreate bhxh-query-api
   ```

### Failure Recovery
1. Inspect `docker logs schema-initializer` for the exact sanitized mismatch or privilege violation.
2. Resolve the underlying database schema/privilege issue explicitly via controlled DBA SQL (never blindly drop volumes).
3. Rerun `schema-initializer` with `--force-recreate` and confirm exit code `0`.
4. Start dependent services: `docker compose -f docker-compose.yml -f docker-compose.query.yml up -d`.

### Existing-Volume Protection
- Never run `docker compose down -v` or delete `postgres_data` / `mongo_data`.
- `schema-initializer` is strictly additive (`IF NOT EXISTS`) and read-validating; it cannot drop tables or wipe volumes.

---

## 11. Current Deployment Limitations

- **Secure Delivery Mode (STEP-08 + STEP-09):** For isolated single-entrypoint deployment through `node-gateway` (with PostgreSQL and backend ports completely private), use [`docker-compose.gateway.yml`](../docker-compose.gateway.yml) (`docker compose -f docker-compose.gateway.yml up -d`) as documented in [`docs/NETWORK_SECURITY.md`](NETWORK_SECURITY.md) and [`docs/NODE_GATEWAY.md`](NODE_GATEWAY.md).
- **Legacy published ports in transitional override:** When running `docker-compose.yml` + `docker-compose.query.yml`, legacy `127.0.0.1:*` bindings remain for backward compatibility and are not network-isolated.
- **No automatic data loading or schema migrations:** Destructive schema evolution remains a manual DBA decision.
- **Runtime testing deferred to STEP-14:** Full multi-container startup verification, empty-DB bootstrap tests, populated-DB rerun tests, and privilege-rejection runtime tests are scheduled for **STEP-14**.
