---
title: Optional OUT Receiver Database Persistence Guide
status: current
last_verified: 2026-12-09
scope: STEP-13 (Independent OUT PostgreSQL 17 Schema & Transactional Import)
---

# Optional OUT Database Persistence (`STEP-13`)

Optional receiver-side PostgreSQL 17 persistence for verified `OUT` exports and batch downloads. **Disabled by default** (`OUT_PERSISTENCE_ENABLED=false`).

> [!IMPORTANT]
> - **Complete database separation:** `out-postgres` uses its own container (`out-postgres`), database (`out_db`), dedicated volume (`out_postgres_data`), private network (`out_database_internal`, `internal: true`), and credentials (`OUT_DB_*`).
> - `OUT` **never** connects to `synthetic-postgres`, **never** reuses `postgres_data`, **never** reads Source `POSTGRES_*` variables, and **never** writes back to the Source System.
> - **No published host port** on `out-postgres` by default.
> - **Runtime verification is deferred to STEP-14.**

---

## 1. Receiver Schema Artifacts (`database/out_init/`)

Initialized idempotently (`CREATE TABLE IF NOT EXISTS`) only when persistence is enabled (`python -m out_consumer init-db` or `out-schema-initializer` under `--profile persistence`). Existing schemas are validated via `information_schema.columns` before every import; tables are never dropped or truncated automatically.

| SQL Artifact | Table | Source Columns | Receiver Metadata | Primary / Uniqueness Key |
|---|---|---|---|---|
| [`001_bhxh.sql`](../database/out_init/001_bhxh.sql) | `public.out_social_insurance` | 26 BHXH cols (`NUMERIC(12,2)` salary, `DATE` dates, `TEXT` IDs) | `out_source_run_id`, `out_received_at` | `(insurance_number, insurance_start_date, employer_tax_token)` |
| [`002_camera.sql`](../database/out_init/002_camera.sql) | `public.out_camera_observations` | 21 Camera cols (`TIMESTAMPTZ` UTC timestamps) | `out_source_run_id`, `out_received_at` | `(observation_id)` |
| [`003_telecom.sql`](../database/out_init/003_telecom.sql) | `public.out_telecom_customers` | 32 Telecom cols (`document_expiry_date` nullable, `TIMESTAMPTZ` `sim_activated_at`) | `batch_id`, `out_received_at` | `(batch_id, sub_id)` |
| [`004_vehicle.sql`](../database/out_init/004_vehicle.sql) | `public.out_vehicle_registrations` | 28 Vehicle cols (`INTEGER` `manufacture_year`, `TIMESTAMPTZ` timestamps) | `batch_id`, `out_received_at` | `(batch_id, plate_number)` |
| [`005_processing_metadata.sql`](../database/out_init/005_processing_metadata.sql) | `public.out_processing_runs`, `public.out_processed_batches` | Audit fields only (no credentials, no raw exceptions) | — | `(run_id)` and `(dataset, batch_id)` |

Zero canonical Ground Truth columns (`person_id`, `vehicle_id`, `trip_id`, etc.) exist in any OUT table.

---

## 2. Snapshot Semantics vs. Source-Key Deduplication

- **BHXH & Camera (source-key tables):**
  - Keyed by source entity/event key: `(insurance_number, insurance_start_date, employer_tax_token)` and `(observation_id)`.
  - **Conflict policy:**
    - Identical existing row → **skip** (`skipped_count` incremented).
    - Same source key with **different field values** → **abort and roll back transaction** (`RECORD_CONFLICT`); never silently overwrites existing receiver data.
  - BHXH `insurance_salary` is parsed via Python `Decimal` into PostgreSQL `NUMERIC(12, 2)` without floating-point precision loss.
- **Telecom & Vehicle (batch-snapshot tables):**
  - Keyed by `(batch_id, sub_id)` and `(batch_id, plate_number)` where `batch_id` is receiver metadata, **not** a source column.
  - **Batch snapshot vs. latest-state distinction:** Multiple published batches containing the same `sub_id` or `plate_number` coexist cleanly as distinct historical batch snapshots without merging into a single latest-state row.
  - Re-importing the exact same `(dataset, batch_id)` with matching `sha256` and `size_bytes` returns `skipped_duplicate_batch` without inserting duplicates; re-importing the same `(dataset, batch_id)` with a **conflicting** checksum/size aborts and rolls back (`BATCH_CHECKSUM_CONFLICT`).
  - Vietnam local CSV timestamps (`DD-MM-YYYY HH:MM:SS` in `sim_activated_at`, `created_at`, `source_updated_at`) are parsed explicitly with `UTC+07:00` into PostgreSQL `TIMESTAMPTZ`, and empty `document_expiry_date` maps cleanly to SQL `NULL`.

---

## 3. Transaction Safety & Failure Recovery

Every import runs inside a single PostgreSQL transaction:
1. Re-verifies the local file's `SHA-256` and `size_bytes` against local `manifest.json`.
2. Validates receiver table schemas.
3. Checks `out_processed_batches` (`SELECT ... FOR UPDATE`) for batch imports.
4. Streams records in bounded memory (line-by-line JSONL or 500-row CSV chunks) with parameterized SQL.
5. Verifies exact imported record count against manifest.
6. Inserts `out_processed_batches` (for batches) and `out_processing_runs` in the **same transaction**, then commits.

On any failure, the entire transaction rolls back, the batch is **not** marked as processed, and the verified local file in `out_data/` remains untouched for inspection or explicit retry.

---

## 4. Enabling Persistence Mode

1. Set in `.env` (independent of Source System `POSTGRES_*` credentials):
   ```dotenv
   OUT_PERSISTENCE_ENABLED=true
   OUT_DB_HOST=out-postgres
   OUT_DB_PORT=5432
   OUT_DB_NAME=out_db
   OUT_DB_USER=out_user
   OUT_DB_PASSWORD=<STRONG_OUT_DB_PASSWORD>
   ```
2. Start the independent OUT PostgreSQL and run one-shot schema init:
   ```bash
   docker compose -f docker-compose.out.yml --profile persistence up -d
   ```
3. Persist an already-verified local artifact explicitly:
   ```bash
   # Persist a downloaded batch
   docker compose -f docker-compose.out.yml --profile cli --profile persistence run --rm \
     -e OUT_PERSISTENCE_ENABLED=true \
     out-consumer persist --dataset telecom --batch-id <batch_uuid>

   # Persist a completed query export
   docker compose -f docker-compose.out.yml --profile cli --profile persistence run --rm \
     -e OUT_PERSISTENCE_ENABLED=true \
     out-consumer persist --dataset bhxh --run-id <run_uuid>
   ```
   Or append `--persist` directly to `query bhxh`, `query camera`, or `batches download`.

---

## 5. Known Limitations

- No incremental CDC or latest-state merge views are built automatically.
- Schema administration and receiver write role share `OUT_DB_USER` by default in single-container `out-postgres` deployments; operators deploying an external managed PostgreSQL instance may separate DBA schema init (`init-db`) from a restricted writer role.
- Runtime PostgreSQL persistence tests and concurrent-import tests are deferred to **STEP-14**.
