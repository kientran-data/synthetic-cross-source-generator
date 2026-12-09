---
title: System Integration & Runtime Verification Report (STEP-14)
status: current
last_verified: 2026-12-09
verified_commit: fad9168
---

# System Integration & Runtime Verification Report (STEP-14)

> **Scope:** Full Docker-based runtime integration, end-to-end data delivery across all four synthetic Vietnamese domains (BHXH/BHYT, AI Camera, Mobile Telecom, Vehicle Registrations), optional OUT PostgreSQL persistence, network/credential isolation, restart persistence, and practical performance verification.
>
> **Environment:** Local Docker Desktop (`Docker 27.5.1`, `Docker Compose v2.32.4-desktop.1`) on Windows host using isolated Compose project namespaces (`-p synthetic-delivery` and `-p synthetic-out`) to protect all pre-existing legacy services and volumes.
>
> **Important Classification:** Local HTTP runtime verification is **PASSED**; remote TLS/HTTPS certificate verification and multi-host production deployment hardening remain **DEFERRED** (`READY_FOR_PRODUCTION: NO`).

---

## 1. Environment & Legacy Resource Protection

| Resource | Verification Result |
|---|---|
| Git branch / HEAD | `deploy` / `fad916816ef7a13e31cde5ff5a0a13da1014c4c3` (all pre-existing working-tree changes preserved) |
| Legacy `synthetic-postgres` | **Untouched & Verified** before and after STEP-14: `camera_observations = 1,000,000`, `vehicle_registrations = 1,000,000`, `camera_publisher_state = 1` |
| Legacy Docker volumes | `synthetic-cross-source-generator_postgres_data`, `synthetic-cross-source-generator_mongo_data` untouched |
| Delivery persistent volumes | Isolated new volumes: `synthetic-delivery_postgres_data`, `synthetic-delivery_object_storage_data` |
| OUT persistent volumes | Isolated new volumes: `synthetic-out_out_data_volume`, `synthetic-out_out_postgres_data` |
| Source CSV immutability | All 4 CSVs in `output/sources/` verified byte-for-byte unchanged via SHA-256 before and after STEP-14 |
| Delivery secrets file | Gitignored local `.env.delivery.local` with distinct random credentials (never committed, never logged) |

---

## 2. Container Image Build & Runtime Status

All 8 delivery and OUT container images built cleanly (`EXIT=0`) using a root `.dockerignore` excluding `.env*`, `output/`, `out_data/`, `generator/`, and `.git/`:

| Compose Project | Service | Base / Pinned Image | Final Status | Published Host Ports |
|---|---|---|---|---|
| `synthetic-delivery` | `postgres` | `postgres:17` | `Up (healthy)` | None |
| `synthetic-delivery` | `schema-initializer` | `python:3.13-slim` | `Exited (0)` (idempotent) | None |
| `synthetic-delivery` | `bhxh-query-api` | `python:3.13-slim` | `Up (healthy)` | None |
| `synthetic-delivery` | `camera-query-api` | `python:3.13-slim` | `Up (healthy)` | None |
| `synthetic-delivery` | `object-storage` | `minio/minio:RELEASE.2024-05-28T17-19-04Z` | `Up (healthy)` | None |
| `synthetic-delivery` | `storage-initializer` | `minio/minio:RELEASE.2024-05-28T17-19-04Z` | `Exited (0)` (idempotent) | None |
| `synthetic-delivery` | `batch-api` | `python:3.13-slim` | `Up (healthy)` | None |
| `synthetic-delivery` | `node-gateway` | `python:3.13-slim` | `Up (healthy)` | `127.0.0.1:8088->8000/tcp` |
| `synthetic-delivery` (`--profile tools`) | `batch-uploader` | `python:3.13-slim` | On-demand CLI (`Exited 0`) | None |
| `synthetic-out` (`--profile persistence`) | `out-postgres` | `postgres:17` | `Up (healthy)` | None |
| `synthetic-out` (`--profile persistence`) | `out-schema-initializer` | `python:3.13-slim` | `Exited (0)` (idempotent) | None |
| `synthetic-out` (`--profile cli`) | `out-consumer` | `python:3.13-slim` | On-demand CLI (`Exited 0`) | None |

---

## 3. Automatic Initialization Verification (Phase 14A)

1. **PostgreSQL Schema Initializer (`schema-initializer`)**:
   - Connected on attempt 1/20, acquired advisory lock `7070701001`, applied `database/init/001_social_insurance.sql`, `database/init/002_camera_observations.sql`, and `database/migrations/002_camera_query_indexes.sql`.
   - Verified `public.social_insurance` (`26` columns, composite PK, `3` indexes) and `public.camera_observations` (`21` columns, PK `observation_id`, `5` indexes).
   - Created and audited least-privilege read-only roles `bhxh_query_ro` (`SELECT` only on `public.social_insurance`) and `camera_query_ro` (`SELECT` only on `public.camera_observations`).
   - Runtime negative DB tests confirmed cross-table `SELECT` and `DELETE` fail with `InsufficientPrivilege`.
   - Re-execution (`--force-recreate`) exited `0`, preserved existing role passwords without rotation, and left data intact.

2. **MinIO Storage Initializer (`storage-initializer`)**:
   - Created private buckets `telecom-batches` and `vehicle-batches` with anonymous access disabled (`private`, policy JSON `{}`).
   - Created restricted IAM policies (`batch-uploader-policy`, `batch-reader-policy`) and distinct IAM users.
   - Runtime negative S3 tests confirmed:
     - Anonymous `GET /telecom-batches` → `HTTP 403`.
     - Reader (`batch-api`): `ListObjectsV2` allowed; `PutObject`, `DeleteObject`, `CreateBucket` → `AccessDenied`.
     - Uploader (`batch-uploader`): `ListObjectsV2` & scoped `PutObject` allowed; `DeleteObject`, `CreateBucket`, and `PutObject` outside `batches/*|manifests/*` → `AccessDenied`.
   - Re-execution (`--force-recreate`) exited `0` and preserved existing IAM credentials.

---

## 4. Source Data Loading & Batch Publishing (Phase 14B)

| Domain | Mechanism | Rows | Columns | Size (bytes) | Verified SHA-256 |
|---|---|---:|---:|---:|---|
| BHXH/BHYT | Explicit-column `COPY` into `synthetic-delivery-postgres-1` (`1.41s`) | `42,099` | `26` | `25,238,295` | `7ff9ca6866ef81ece646c39620a63979ed393d260a4ef7555b04107d1039f9c3` |
| AI Camera | Explicit-column `COPY` (`ISO, DMY`, `Asia/Ho_Chi_Minh`, `1.78s`) | `50,000` | `21` | `27,888,823` | `b63eb626c96f8b6722f2056d4e0ed94fa0c22a5522587375f16f21d6df0b4298` |
| Telecom | `batch-uploader upload --dataset telecom` (`batch_id=e85330ce-a987-4e11-8ef7-25a30e0dc2ec`) | `32,432` | `32` | `24,716,839` | `c3ca69ba5fb352b0754f016853f9233b844670d9cf4581614f5c52f9e85802d3` |
| Vehicle | `batch-uploader upload --dataset vehicle` (`batch_id=be0850ff-f2b6-4aa1-a41a-46fc33a7e9f2`) | `50,000` | `28` | `31,946,771` | `067cb36ea38355f8e2ffcbfc2dddcd47fccb95aa19e37b8bbc884e7d865b8bba` |

- **BHXH quality checks**: `35,000` distinct `insurance_number`, `3,991` leading-zero `insurance_number`, `42,099` leading-zero `identity_document_number`, dates `2010-01-01`..`2026-09-26`, salary `5000000.00`..`30000000.00`.
- **Camera quality checks**: `50,000` distinct `observation_id`, `20` cameras, `4` Vietnamese Unicode roads, UTC range `2026-10-19T23:00:02Z`..`2026-10-26T13:08:58Z`, `0` rows with `source_updated_at < observed_at`.

---

## 5. Gateway Query, Batch Streaming & End-to-End OUT Delivery (Phase 14B–14C)

- **Gateway Query APIs (`/api/v1/bhxh`, `/api/v1/camera/observations`)**:
  - All representative valid queries (date range, Vietnamese Unicode province/road_name, TZ-aware timestamps, combined paginated queries, empty ranges) matched independent SQL counts 100%.
  - All representative invalid queries (missing filter `400 FILTER_REQUIRED`, invalid date/timestamp `422`, reversed range `422 INVALID_DATE_RANGE`, extreme `9999-12-31` `422`, `page=0`, `page_size=101`, duplicate params, unknown params) returned sanitized envelopes with zero HTTP 500s.
- **Gateway Batch APIs (`/api/v1/batches/{dataset}`, `/{batch_id}`, `/download`)**:
  - Both >10 MiB CSV files (`24.7 MB` Telecom, `31.9 MB` Vehicle) streamed cleanly at `~134.6 MiB/s` with `Content-Type: text/csv; charset=utf-8`, exact `Content-Length`, `Content-Disposition`, and exact `X-Content-SHA256` match.
- **OUT Connectivity (`OUT-001`)**:
  - Verified both containerized `gateway_edge` overlay (`docker-compose.out.edge.yml` → `http://node-gateway:8000`) and standalone host CLI (`http://127.0.0.1:8088`).
- **Full 4-Source OUT Retrieval & 100% Data Integrity Parity**:
  - **BHXH** (`run_id=be8b59a8-9d0d-4715-ad92-c4e2231a407f`): `42,099` rows × `26` fields = **`1,094,574` field comparisons, `0` mismatches, `0` Ground Truth fields**, `duplicate_check_exact=true` (`_DiskKeyTracker` SQLite temp cleaned up).
  - **Camera** (`run_id=1b92db79-2413-4d71-98a4-171a3d47a5d2`): `50,000` rows × `21` fields = **`1,050,000` field comparisons, `0` mismatches, `0` Ground Truth fields**, `duplicate_check_exact=true`.
  - **Telecom** (`batch_id=e85330ce-a987-4e11-8ef7-25a30e0dc2ec`): `32,432` rows, `32` cols, `24,716,839` bytes, exact SHA-256 match, `0` Ground Truth fields.
  - **Vehicle** (`batch_id=be0850ff-f2b6-4aa1-a41a-46fc33a7e9f2`): `50,000` rows, `28` cols, `31,946,771` bytes, exact SHA-256 match, `0` Ground Truth fields.
  - Zero leftover `*.tmp` files in `out_data_volume`.

---

## 6. Optional OUT PostgreSQL Persistence, Idempotency & Concurrency

- Activated independently via `--profile persistence` (`out-postgres` + `out-schema-initializer`): created all 6 tables (`out_social_insurance`, `out_camera_observations`, `out_telecom_customers`, `out_vehicle_registrations`, `out_processed_batches`, `out_processing_runs`) with zero host ports published.
- **Persisted Counts**:
  - `out_social_insurance`: `42,099`
  - `out_camera_observations`: `50,000`
  - `out_telecom_customers`: `32,432`
  - `out_vehicle_registrations`: `50,000`
  - `out_processed_batches`: `2`
  - `out_processing_runs`: `9`
- **Concurrent Fresh-Batch Import (`OUT-002`)**: Two parallel `out-consumer persist --dataset telecom` invocations launched simultaneously on the fresh Telecom batch serialized cleanly via `pg_advisory_xact_lock(hashtextextended(...))`: one committed `32,432` rows (`status=completed`), the other returned `inserted_count=0, skipped_count=32432, status=skipped_duplicate_batch`, with zero unhandled `UniqueViolation`.
- **Re-Import Idempotency**: Re-importing all 4 datasets resulted in `inserted_count=0` and exact row counts preserved.
- **Conflict Rollback**: Isolated `/tmp` tests confirmed `BATCH_CHECKSUM_CONFLICT` (Telecom) and `RECORD_CONFLICT` (BHXH altered `full_name` on existing PK) raised `PersistenceError` and rolled back without mutating persisted OUT data.

---

## 7. Security, Network Isolation, Restart & Performance (Phase 14D)

- **Authentication**: Missing token (`401`), wrong token (`401`), internal backend token (`401`), duplicate `Authorization` header (`401`), and query-string credential (`422`) all rejected cleanly.
- **Network Isolation (Live Socket Probes)**:
  - `node-gateway`: CAN connect to `bhxh-query-api:8005`, `camera-query-api:8002`, `batch-api:8006`; CANNOT resolve/reach `postgres:5432` or `object-storage:9000` (`gaierror`).
  - `out-consumer` (on `gateway_edge` + `out_database_internal`): CAN connect to `node-gateway:8000` and `out-postgres:5432`; CANNOT resolve/reach `postgres:5432`, `bhxh-query-api:8005`, `camera-query-api:8002`, `batch-api:8006`, or `object-storage:9000` (`gaierror`).
  - Verified `Internal=true` on `query_internal`, `database_internal`, `batch_internal`, `storage_internal`, and `out_database_internal`.
- **Log Sanitization**: Automated scan across all 7 delivery/OUT containers found `0` credential/token leaks; after suppressing `httpx`/`httpcore` INFO logging, `node-gateway` logs only sanitized route templates (`route=/api/v1/...`) with zero raw query strings or PII.
- **Non-Destructive Restart**: Restarted all delivery services and `out-postgres`; Gateway returned `ready` within `2s`, and all source DB rows, MinIO batches, OUT files, and OUT DB rows persisted intact.
- **Practical Performance & `GW-003` Recovery**:
  - `EXPLAIN (ANALYZE, BUFFERS)`: BHXH date-range `Index Only Scan using idx_social_insurance_start_date` (`0.063 ms`, `Heap Fetches: 0`); Camera road+date `Index Only Scan using idx_camera_observations_road_observed` (`0.072 ms`, `Heap Fetches: 0`).
  - Gateway 5× warm queries: BHXH median `14.6 ms` (`12.6–33.8 ms`), Camera median `14.3 ms` (`11.2–15.6 ms`).
  - Streaming download throughput: `~134.6 MiB/s` (first run) / `~69.5 MiB/s` (post-abort run).
  - `GW-003` client disconnect recovery: aborted Vehicle stream at `262,144` bytes; immediately following full download (`31,946,771` bytes, `sha_match=True`) and `/health` succeeded with bounded memory (`node-gateway: 37.4 MiB`, `batch-api: 58.7 MiB`, `bhxh-query-api: 41.7 MiB`, `camera-query-api: 40.7 MiB`, `object-storage: 248.8 MiB`).

---

## 8. Defects Found & Resolved During STEP-14

| ID | Severity | Finding | Fix Applied & Verified |
|---|---|---|---|
| `S3-001` | High | `quay.io/minio/minio:RELEASE.2025-04-22T22-12-26Z` and `quay.io/minio/mc:RELEASE.2025-04-16T18-13-26Z` returned `401 Unauthorized` on anonymous pull | Switched default pinned image in `docker-compose.gateway.yml`, `services/storage_initializer/Dockerfile`, and `.env.example` to verified official `minio/minio:RELEASE.2024-05-28T17-19-04Z` (bundles `minio`, `mc`, `curl`) |
| `DEFECT-14-01` | High | `storage-initializer` failed because `mc anonymous get` outputs `private` (and `get-json` outputs `{}`) rather than `*none*` | Updated `services/storage_initializer/init.sh` to accept `*private*|*none*` AND enforce `mc anonymous get-json == {}`; verified `exit 0` + idempotent re-run |
| `DEFECT-14-02` | Medium | `httpx` INFO logger in `node-gateway` and `out-consumer` printed raw request URLs including query parameters | Raised `httpx` and `httpcore` loggers to `WARNING` in `services/node_gateway/main.py` and `services/out_consumer/out_consumer/cli.py`; verified clean sanitized logs |
| `COMPOSE-ISO` | High | Fixed `container_name:` in `docker-compose.gateway.yml` and `docker-compose.out.yml` collided with running legacy containers (`synthetic-postgres`, `camera-query-api`) | Removed fixed `container_name:` directives so Compose project names (`-p synthetic-delivery`, `-p synthetic-out`) isolate containers and volumes safely; added root `.dockerignore` |
| `OUT-001` | Medium | Same-host containerized OUT needed clean `gateway_edge` connectivity | Added `docker-compose.out.edge.yml` overlay attaching only `out-consumer` to external `gateway_edge`; verified both `http://node-gateway:8000` and host `http://127.0.0.1:8088` |
| `OUT-002` | Medium | Concurrent fresh-batch persist risked `UniqueViolation` race on `out_processed_batches` | Added `pg_advisory_xact_lock(hashtextextended(...))` in `services/out_consumer/out_consumer/persistence.py`; verified live with parallel Telecom persist workers |
| `OUT-003` | Low | Batch download stream needed explicit raw-byte `Content-Encoding` assertion | Added `Content-Encoding` (`""` or `"identity"`) guard before `iter_bytes()` in `services/out_consumer/out_consumer/gateway_client.py` |
| `OUT-004` | Low | Query export dedup set capped at 250k keys in RAM | Replaced with ephemeral disk-backed SQLite `_DiskKeyTracker` (`keys.sqlite.tmp`, cleaned in `finally`) in `services/out_consumer/out_consumer/query_consumer.py` |

---

## 9. Deferred Items & Known Limitations (Non-Production Scope)

- **Remote HTTPS / TLS verification (`DEFERRED`)**: Local integration tested over loopback/Docker HTTP (`OUT_ALLOW_INSECURE_HTTP=true`). External TLS termination (reverse proxy/load balancer with valid certificates) must be validated in target staging/production environment before enabling external traffic.
- **MinIO Conditional Overwrite (`S3-004`)**: `batch-uploader` generates unique UUID `batch_id`s and performs pre-upload `head_object` checks; server-side atomic conditional write (`If-None-Match: *`) depends on S3/MinIO release support (`RELEASE.2024-05-28` vs newer releases / AWS S3).
- **Single-host practical benchmark only**: Measured throughput and latency reflect local Docker Desktop performance on synthetic snapshots (`42,099` BHXH, `50,000` Camera, `32,432` Telecom, `50,000` Vehicle), not formal multi-user production load testing.

---

## 10. Verified Deployment & Operator Commands

```powershell
# 1. Start Source System delivery stack (isolated project)
docker compose --env-file .env.delivery.local -p synthetic-delivery -f docker-compose.gateway.yml up -d --build

# 2. Publish Telecom & Vehicle batches (manual operator command)
docker compose --env-file .env.delivery.local -p synthetic-delivery -f docker-compose.gateway.yml --profile tools run --rm batch-uploader upload --dataset telecom
docker compose --env-file .env.delivery.local -p synthetic-delivery -f docker-compose.gateway.yml --profile tools run --rm batch-uploader upload --dataset vehicle

# 3. Run OUT Consumer via gateway_edge (file-only mode)
docker compose --env-file .env.delivery.local -p synthetic-out -f docker-compose.out.yml -f docker-compose.out.edge.yml --profile cli run --rm out-consumer health
docker compose --env-file .env.delivery.local -p synthetic-out -f docker-compose.out.yml -f docker-compose.out.edge.yml --profile cli run --rm out-consumer query bhxh --from-date 2010-01-01 --to-date 2026-12-31 --page-size 100
docker compose --env-file .env.delivery.local -p synthetic-out -f docker-compose.out.yml -f docker-compose.out.edge.yml --profile cli run --rm out-consumer query camera --observed-at-from 2026-10-19T00:00:00Z --observed-at-to 2026-10-27T00:00:00Z --page-size 100
docker compose --env-file .env.delivery.local -p synthetic-out -f docker-compose.out.yml -f docker-compose.out.edge.yml --profile cli run --rm out-consumer batches download --dataset telecom --all
docker compose --env-file .env.delivery.local -p synthetic-out -f docker-compose.out.yml -f docker-compose.out.edge.yml --profile cli run --rm out-consumer batches download --dataset vehicle --all

# 4. Optional independent OUT PostgreSQL persistence
docker compose --env-file .env.delivery.local -p synthetic-out -f docker-compose.out.yml --profile persistence up -d
docker compose --env-file .env.delivery.local -p synthetic-out -f docker-compose.out.yml --profile cli --profile persistence run --rm -e OUT_PERSISTENCE_ENABLED=true out-consumer persist --dataset telecom --batch-id <batch_uuid>
```
