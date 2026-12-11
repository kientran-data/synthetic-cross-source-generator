# Synthetic Cross-Source Data Platform (V2)

## 1. Project Overview

Synthetic cross-source data delivery and benchmarking platform built around **strictly two custom Docker images** (`synthetic-query-api:v2` for IN and `synthetic-out-runner:v2` for OUT) plus official third-party infrastructure images (`postgres:17`, `rustfs/rustfs:1.0.7`, and optional `mongo:8`).

The original synthetic data generator ([generator/notebooks/generate.ipynb](generator/notebooks/generate.ipynb)) and reference datasets ([generator/data/](generator/data/)) are preserved unchanged.

---

## 2. IN / OUT Architecture

```text
  IN SYSTEM (docker-compose.in.yml)                  OUT SYSTEM (docker-compose.out.yml)
  ┌────────────────────────────────────────┐         ┌──────────────────────────────────────┐
  │ postgres:17 (in_db_internal only)      │         │ out-runner [synthetic-out-runner:v2] │
  │   └─ /docker-entrypoint-initdb.d/      │         │  • idle container (docker exec jobs) │
  │         │                              │  HTTP   │  • query / benchmark / k6 / batch /  │
  │   ┌─────┴──────┐                       │ ──────▶ │    s3 / report / health              │
  │   ▼            ▼                       │ Bearer  │  • offline HTML + SVG reports        │
  │ bhxh-api    camera-api                 │         │              │                       │
  │ [synthetic-query-api:v2 — single image]│         │              ▼ (--profile mongo)     │
  │                                        │  S3v4   │          mongo:8                     │
  │ rustfs:1.0.7 (+ opt. --profile batch)  │ ──────▶ │    (out_mongo_internal only)         │
  └────────────────────────────────────────┘  or HTTP└──────────────────────────────────────┘
```

### Connectivity (Local vs Two-Host Deployment)

- **Single-host local deployment:** OUT reaches IN APIs/RustFS via `http://host.docker.internal:<port>` (configured via `extra_hosts` in `docker-compose.out.yml`).
- **Two-host remote deployment:** Place a TLS reverse proxy (HTTPS/443) in front of the IN API/S3 endpoints on Host A, keep `postgres:17` (`in_db_internal`) and `mongo:8` (`out_mongo_internal`) strictly private, and pass the remote `https://<in-host>/...` URLs to `out-runner` on Host B.
- **Batch retrieval options:** Both **Direct S3 (`out-runner s3`)** with dedicated read-only RustFS IAM credentials and **HTTP Batch Mode (`--profile batch`, `out-runner batch`)** are supported inside the two-image architecture without adding a third custom image.

---

## 3. Environment Configuration

Copy the official templates and replace all `CHANGE_ME_*` placeholders before starting containers. Never commit `.env.in` or `.env.out`.

```powershell
Copy-Item .env.in.example .env.in
Copy-Item .env.out.example .env.out
```

- **IN (`.env.in`):** `POSTGRES_*`, `BHXH_DB_READER_*`, `CAMERA_DB_READER_*`, `BHXH_AUTH_TOKENS` (JSON array), `CAMERA_AUTH_TOKENS` (JSON array), `BATCH_AUTH_TOKENS` (JSON array), `RUSTFS_ACCESS_KEY`, `RUSTFS_SECRET_KEY`, `S3_BUCKET`, host ports.
- **OUT (`.env.out`):** `OUT_REPORTS_HOST_DIR`, `BHXH_API_TOKEN`, `CAMERA_API_TOKEN`, `BATCH_API_TOKEN`, read-only `S3_ACCESS_KEY`/`S3_SECRET_KEY`, optional `MONGO_*` variables.

---

## 4. Generic API `config.json`

Each `synthetic-query-api:v2` instance serves a single PostgreSQL table defined by a read-only mounted JSON file (`CONFIG_PATH=/config/config.json`). On startup, the API introspects `pg_catalog` and fails closed (`SchemaValidationError`) if any table, column, type, or `SELECT` privilege mismatches.

- Built-in configs: [configs/bhxh.json](configs/bhxh.json) (26 fields) and [configs/camera.json](configs/camera.json) (21 fields).
- Adding a new PostgreSQL table requires only a new `config.json` and read-only DB credentials — zero code changes and zero image rebuilds.
- Supports `string`, `integer`, `decimal`, `boolean`, `date`, `timestamp` filters (`eq`, `gte`, `lte`, `gt`, `lt`, `in`), strict validation, parameterized `psycopg.sql` queries, multi-token constant-time Bearer auth (`AUTH_TOKENS`), and both offset (`page`/`page_size`) and keyset (`cursor`/`page_size`) pagination.

---

## 5. Docker Images & Deployment

### Published Docker Hub Images (V2 Release)

Repository: `kientn2003/synthetic-cross-source-generator` (platform: `linux/amd64`)

| Component | Versioned Tag (Immutable) | Floating Tag | Registry Digest |
|---|---|---|---|
| **IN — Generic Query / Batch API** | `kientn2003/synthetic-cross-source-generator:in-v2-b450cb5` | `kientn2003/synthetic-cross-source-generator:in-v2` | `sha256:ed4e8e3be9e4f017a98c8544d8a789170005dbf4aa666018f1d0b48774a29a5b` |
| **OUT — Generic OUT Runner (+ k6 v2.4.0)** | `kientn2003/synthetic-cross-source-generator:out-v2-b450cb5` | `kientn2003/synthetic-cross-source-generator:out-v2` | `sha256:5757249d665ed1181825d3509147119762c8d30723ce495a783e4fc8c7422a93` |

Third-party infrastructure images: `postgres:17`, `rustfs/rustfs:1.0.7`, optional `mongo:8`.

```powershell
# Pull prebuilt custom images directly from Docker Hub
docker pull kientn2003/synthetic-cross-source-generator:in-v2-b450cb5
docker pull kientn2003/synthetic-cross-source-generator:out-v2-b450cb5
```

### Start IN System (Registry Pull by Default, or Local `--build`)

```powershell
# Deploy using published Docker Hub image (no local build required):
docker compose -p synthetic-v2-in --env-file .env.in -f docker-compose.in.yml up -d

# Or rebuild locally from source:
docker compose -p synthetic-v2-in --env-file .env.in -f docker-compose.in.yml up -d --build
```

Include optional HTTP Batch APIs (reusing the exact same IN image in `SERVICE_MODE=batch`):

```powershell
docker compose -p synthetic-v2-in --env-file .env.in -f docker-compose.in.yml --profile batch up -d
```

### Start OUT System

```powershell
# Default (no MongoDB, pulls published Docker Hub image):
docker compose -p synthetic-v2-out --env-file .env.out -f docker-compose.out.yml up -d

# With optional MongoDB sink:
docker compose -p synthetic-v2-out --env-file .env.out -f docker-compose.out.yml --profile mongo up -d
```

*(Override `IN_IMAGE` / `OUT_IMAGE` in `.env.in` / `.env.out` to pin a different tag or local build tag.)*

---

## 6. PostgreSQL Data Loading

On a fresh volume, official `postgres:17` automatically runs `database/init/001_social_insurance.sql`, `002_camera_observations.sql`, and `003_init_roles.sh` (creating least-privilege read-only roles per table).

Load generated CSV files manually into PostgreSQL (example for BHXH and Camera):

```powershell
docker cp output\sources\src_social_insurance.csv synthetic-v2-in-postgres-1:/tmp/src_social_insurance.csv
docker exec synthetic-v2-in-postgres-1 psql -U postgres_admin -d synthetic_db -c `
  "COPY public.social_insurance FROM '/tmp/src_social_insurance.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8');"

docker cp output\sources\src_camera_observation.csv synthetic-v2-in-postgres-1:/tmp/src_camera_observation.csv
docker exec synthetic-v2-in-postgres-1 psql -U postgres_admin -d synthetic_db -c `
  "SET DateStyle = 'ISO, DMY'; SET TimeZone = 'Asia/Ho_Chi_Minh'; COPY public.camera_observations FROM '/tmp/src_camera_observation.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8');"
```

---

## 7. RustFS Usage & Read-Only Access Control

`rustfs/rustfs:1.0.7` exposes S3v4 API on `${RUSTFS_API_PORT:-9000}` and Web Console on `${RUSTFS_CONSOLE_PORT:-9001}` (localhost-bound by default) with private buckets.

**Least-privilege read-only credentials for OUT:** Never provide RustFS root credentials to OUT. Create a custom read-only policy (`s3:GetBucketLocation`, `s3:ListBucket` on `arn:aws:s3:::<bucket>` and `s3:GetObject` on `arn:aws:s3:::<bucket>/*`) and a dedicated read-only user via RustFS Admin API v3 (`PUT /rustfs/admin/v3/add-canned-policy`, `PUT /rustfs/admin/v3/add-user`, `PUT /rustfs/admin/v3/set-user-or-group-policy`, signed with SigV4 + `x-amz-content-sha256`) or the RustFS Console, then assign that user's keypair to `.env.out`.

---

## 8. OUT Runner Commands (`docker exec`)

Tokens are passed exclusively by environment variable name (`--token-env`), never as raw CLI arguments.

```powershell
# Health check
docker exec synthetic-v2-out-out-runner-1 out-runner health `
  --url http://host.docker.internal:8001/health `
  --url http://host.docker.internal:8002/health

# Query retrieval (cursor pagination, no data persistence)
docker exec synthetic-v2-out-out-runner-1 out-runner query `
  --url http://host.docker.internal:8001/api/v1/bhxh --source-name bhxh `
  --token-env BHXH_API_TOKEN --param from_date=2025-01-01 `
  --pagination cursor --page-size 100 --save-data false

# Direct S3/RustFS streaming download (read-only credentials, SHA-256 verified)
docker exec synthetic-v2-out-out-runner-1 out-runner s3 `
  --action download --endpoint-url http://host.docker.internal:9000 `
  --bucket synthetic-batches --key batches/telecom/v2-test-001/src_telecom_customers.csv `
  --save-data true --file /data/downloads/src_telecom_customers.csv

# HTTP Batch streaming download (when --profile batch is active)
docker exec synthetic-v2-out-out-runner-1 out-runner batch `
  --url http://host.docker.internal:8003/api/v1/batches/v2-test-001/download `
  --token-env BATCH_API_TOKEN --save-data true
```

---

## 9. MongoDB Optional Persistence

Enable MongoDB only when starting OUT with `--profile mongo` and running jobs with `--save-data true --sink mongo`:

```powershell
# Record-level storage (--mongo-mode record) or page-level (--mongo-mode response)
docker exec synthetic-v2-out-out-runner-1 out-runner query `
  --url http://host.docker.internal:8001/api/v1/bhxh --source-name bhxh `
  --token-env BHXH_API_TOKEN --param from_date=2025-01-01 `
  --pagination cursor --page-size 100 `
  --save-data true --sink mongo --mongo-collection bhxh_records --mongo-mode record
```

When `--save-data false` (default), `out-runner` does not connect to or require MongoDB.

---

## 10. Performance Reports

Run target-RPS benchmarks (`benchmark`) or bundled Grafana `k6 v2.4.0` (`k6`):

```powershell
docker exec synthetic-v2-out-out-runner-1 out-runner benchmark `
  --url http://host.docker.internal:8001/api/v1/bhxh --source-name bhxh `
  --token-env BHXH_API_TOKEN --param from_date=2025-01-01 `
  --workers 8 --duration 15 --target-rps 50 --save-data false

docker exec synthetic-v2-out-out-runner-1 out-runner k6 `
  --url http://host.docker.internal:8002/api/v1/camera/observations `
  --token-env CAMERA_API_TOKEN --param observed_at_from=2026-10-20 --param page_size=100 `
  --vus 10 --duration 30s
```

Every job writes six sanitized artifacts to `./out_reports/<job_id>/`:
- `job_config.json` (secrets omitted)
- `summary.json` (RPS, error rate, records/s, MB/s, latency min/avg/P50/P95/P99/max)
- `metrics.csv` (1-second time-series)
- `errors.jsonl`
- `execution.log`
- `report.html` (standalone offline HTML with inline SVG charts; zero external CDN dependencies)
