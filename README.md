# Synthetic Cross-Source Data Platform (V2)

Config-driven synthetic cross-source data generation, delivery, and benchmarking platform built around **strictly two custom Docker images** (`synthetic-query-api:v2` for IN and `synthetic-out-runner:v2` for OUT) plus official third-party infrastructure images (`postgres:17`, `rustfs/rustfs:1.0.7`, and optional `mongo:8`).

---

## 1. Architecture Overview

```text
                           ┌───────────────────────────────────────────────┐
                           │             IN SYSTEM (docker-compose.in.yml) │
                           │                                               │
  Generator V2             │  ┌─────────────────────┐  ┌────────────────┐ │
  (10M rows/dataset) ──────┼─▶│ postgres:17         │  │ rustfs:1.0.7   │ │
                           │  │ (/initdb.d/*.sql,sh)│  │ (S3 + Console) │ │
                           │  └──────────┬──────────┘  └───────┬────────┘ │
                           │             │ in_db_internal      │          │
                           │    ┌────────┴────────┐            │          │
                           │    ▼                 ▼            ▼          │
                           │  bhxh-api       camera-api   (opt) batch-api │
                           │  [synthetic-query-api:v2 — single IN image]  │
                           └────┬─────────────────┬────────────┬──────────┘
                                │ HTTP + Bearer   │            │ S3 / HTTP
                                ▼                 ▼            ▼
                           ┌───────────────────────────────────────────────┐
                           │            OUT SYSTEM (docker-compose.out.yml)│
                           │                                               │
                           │  out-runner [synthetic-out-runner:v2]         │
                           │  (idle container; jobs via `docker exec`)     │
                           │   • query / benchmark / k6 / batch / s3       │
                           │   • offline HTML + SVG reports (/data/reports)│
                           │                      │ (optional --profile    │
                           │                      ▼  mongo, save-data=true)│
                           │                   mongo:8                     │
                           └───────────────────────────────────────────────┘
```

### Design Guarantees

- **Strictly two custom Docker images:**
  1. `synthetic-query-api:v2` (`services/query_api/Dockerfile`) — generic config-driven FastAPI Query API (also supports `SERVICE_MODE=batch` for optional HTTP batch delivery without adding a 3rd image).
  2. `synthetic-out-runner:v2` (`services/out_runner/Dockerfile`) — generic CLI job execution engine with bundled pinned Grafana `k6 v2.4.0`, optional MongoDB sink, and standalone offline HTML visualization.
- **Official third-party images only:** `postgres:17`, `rustfs/rustfs:1.0.7`, `mongo:8` (optional).
- **Zero hardcoded dataset schemas** in API code; every source table, filter parameter, output column, and sort order is declared in `config.json` and validated against `pg_catalog` at startup.
- **Decoupled IN / OUT deployments:** neither stack depends on the other's internal network or credentials.

---

## 2. Repository Structure

```text
synthetic-cross-source-generator/
├── configs/
│   ├── bhxh.json                    # Generic Query API config for public.social_insurance (26 cols)
│   └── camera.json                  # Generic Query API config for public.camera_observations (21 cols)
├── database/
│   ├── init/
│   │   ├── 001_social_insurance.sql # Official postgres:17 initdb table & indexes
│   │   ├── 002_camera_observations.sql
│   │   └── 003_init_roles.sh        # Least-privilege read-only role bootstrap (ENV-driven)
│   └── loaders/
│       └── load_camera_observation.ipynb
├── generator/
│   ├── data/reference/              # Vietnamese reference catalogs (names, addresses, jobs, plates, roads)
│   ├── notebooks/generate.ipynb     # Interactive notebook generator
│   └── scripts/generate_scaled.py   # Memory-bounded streaming generator (10K -> 10M rows/dataset)
├── services/
│   ├── query_api/                   # Custom Image #1: synthetic-query-api:v2
│   └── out_runner/                  # Custom Image #2: synthetic-out-runner:v2 (+ pinned k6 v2.4.0)
├── tests/v2/                        # Automated V2 unit, negative & cross-source integrity tests
├── docker-compose.in.yml            # IN stack (PostgreSQL, RustFS, bhxh-api, camera-api, optional batch)
├── docker-compose.out.yml           # OUT stack (out-runner, optional --profile mongo)
├── .env.in.example                  # IN environment template (placeholders only)
├── .env.out.example                 # OUT environment template (placeholders only)
└── README.md
```

---

## 3. Environment Configuration

Copy the templates and replace all `CHANGE_ME_*` placeholders before starting containers. Never commit `.env.in` or `.env.out`.

```powershell
Copy-Item .env.in.example .env.in
Copy-Item .env.out.example .env.out
```

Key environment variables:

- **IN (`.env.in`):** `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `BHXH_DB_READER_USER`, `BHXH_DB_READER_PASSWORD`, `CAMERA_DB_READER_USER`, `CAMERA_DB_READER_PASSWORD`, `BHXH_AUTH_TOKENS` (JSON array), `CAMERA_AUTH_TOKENS` (JSON array), `RUSTFS_ACCESS_KEY`, `RUSTFS_SECRET_KEY`.
- **OUT (`.env.out`):** `BHXH_API_TOKEN`, `CAMERA_API_TOKEN`, `BATCH_API_TOKEN`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `MONGO_INITDB_ROOT_USERNAME`, `MONGO_INITDB_ROOT_PASSWORD`, `MONGO_URI`.

---

## 4. Starting the IN System (`docker-compose.in.yml`)

Build `synthetic-query-api:v2` once and start PostgreSQL, RustFS, BHXH API, and Camera API:

```powershell
docker compose -p synthetic-v2-in --env-file .env.in -f docker-compose.in.yml up -d --build
```

Optional HTTP batch APIs (reusing the same `synthetic-query-api:v2` image):

```powershell
docker compose -p synthetic-v2-in --env-file .env.in -f docker-compose.in.yml --profile batch up -d
```

Verify health:

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health
Invoke-RestMethod http://127.0.0.1:8002/health
```

- **PostgreSQL** runs on isolated internal network `in_db_internal` (not exposed publicly). Official `/docker-entrypoint-initdb.d/` scripts create both tables, indexes, and least-privilege read-only roles automatically on fresh volumes.
- **RustFS** (`rustfs/rustfs:1.0.7`) listens on `127.0.0.1:9000` (S3 API) and `127.0.0.1:9001` (Web Console).

---

## 5. Starting the OUT System (`docker-compose.out.yml`)

### Without MongoDB (default — pure retrieval / benchmark / local files)

```powershell
docker compose -p synthetic-v2-out --env-file .env.out -f docker-compose.out.yml up -d --build
```

### With optional MongoDB sink (`--profile mongo`)

```powershell
docker compose -p synthetic-v2-out --env-file .env.out -f docker-compose.out.yml --profile mongo up -d --build
```

`out-runner` stays running cleanly (`sleep infinity`) and accepts runtime jobs via `docker exec`.

---

## 6. Generic Query API `config.json` Guide

Every API instance serves a single PostgreSQL table configured by a read-only mounted JSON file (`CONFIG_PATH=/config/config.json`). On startup, the API introspects `pg_catalog` and fails closed if any table, column, type, or `SELECT` privilege is invalid.

Example — adding a brand-new table `public.products` with **zero code changes and zero image rebuild**:

```json
{
  "config_version": 1,
  "source_name": "products",
  "endpoint": "/api/v1/products",
  "database": { "schema": "public", "table": "products" },
  "input_parameters": [
    { "name": "category", "column": "category", "type": "string", "operator": "eq" },
    { "name": "min_price", "column": "price", "type": "decimal", "operator": "gte" }
  ],
  "output_fields": ["product_id", { "column": "product_name", "alias": "name" }, "price"],
  "pagination": { "enabled": true, "default_page_size": 50, "max_page_size": 100, "supports_cursor": true },
  "validation": { "require_at_least_one_filter": true, "reject_unknown_parameters": true, "reject_duplicate_parameters": true },
  "order_by": [{ "column": "product_id", "direction": "asc" }]
}
```

Supported parameter types: `string`, `integer`, `decimal`, `boolean`, `date`, `timestamp` (with optional `accept_date_only`, `date_only_timezone`, `date_only_upper_exclusive`, `range_start_param`). Supported operators: `eq`, `gte`, `lte`, `gt`, `lt`, `in`. Both classic `page`/`page_size` and high-scale keyset `cursor`/`page_size` pagination are supported.

---

## 7. Manual Data Loading (PostgreSQL & RustFS)

### Load CSV / CSV.GZ into PostgreSQL (example using `docker exec`)

```powershell
# Uncompressed CSV example:
Get-Content -Raw -Encoding Byte output\sources\src_social_insurance.csv | `
  docker exec -i synthetic-v2-in-postgres-1 psql -U postgres_admin -d synthetic_db -c `
  "COPY public.social_insurance FROM STDIN WITH (FORMAT csv, HEADER true)"
```

### Initialize RustFS Bucket & Upload Telecom / Vehicle Batches via `out-runner`

```powershell
docker exec synthetic-v2-out-out-runner-1 out-runner s3 `
  --action init-bucket --endpoint-url http://host.docker.internal:9000 --bucket synthetic-batches

docker exec synthetic-v2-out-out-runner-1 out-runner s3 `
  --action upload --endpoint-url http://host.docker.internal:9000 `
  --bucket synthetic-batches --key batches/telecom/v2/src_telecom_customers.csv.gz `
  --file /data/downloads/src_telecom_customers.csv.gz
```

---

## 8. Running OUT Jobs via `docker exec`

Tokens are always referenced by environment variable name (`--token-env`), never passed as literal CLI arguments.

### Query Job (benchmark / no persistence: `--save-data false`)

```powershell
docker exec synthetic-v2-out-out-runner-1 out-runner query `
  --url http://host.docker.internal:8001/api/v1/bhxh `
  --source-name bhxh `
  --token-env BHXH_API_TOKEN `
  --param from_date=2020-01-01 `
  --param to_date=2026-10-26 `
  --pagination cursor `
  --page-size 100 `
  --max-pages 50 `
  --target-rps 20 `
  --save-data false
```

### Query Job with Optional MongoDB Persistence (`--save-data true --sink mongo`)

```powershell
docker exec synthetic-v2-out-out-runner-1 out-runner query `
  --url http://host.docker.internal:8001/api/v1/bhxh `
  --source-name bhxh `
  --token-env BHXH_API_TOKEN `
  --param from_date=2025-01-01 `
  --pagination cursor --page-size 100 --max-pages 20 `
  --save-data true --sink mongo --mongo-collection bhxh_records --mongo-mode record
```

### Direct S3/RustFS Streaming Download (with SHA-256 verification)

```powershell
docker exec synthetic-v2-out-out-runner-1 out-runner s3 `
  --action download --endpoint-url http://host.docker.internal:9000 `
  --bucket synthetic-batches --key batches/telecom/v2/src_telecom_customers.csv.gz `
  --save-data true --file /data/downloads/src_telecom_customers.csv.gz
```

---

## 9. Performance Testing (`benchmark` and Bundled `k6`)

### Python Multi-Worker Target-RPS Benchmark

```powershell
docker exec synthetic-v2-out-out-runner-1 out-runner benchmark `
  --url http://host.docker.internal:8002/api/v1/camera/observations `
  --source-name camera `
  --token-env CAMERA_API_TOKEN `
  --param observed_at_from=2026-10-20 `
  --param observed_at_to=2026-10-26 `
  --workers 8 --duration 30 --target-rps 50 --save-data false
```

### Bundled Grafana k6 (`v2.4.0`, SHA-256 verified at image build)

```powershell
docker exec synthetic-v2-out-out-runner-1 out-runner k6 `
  --url http://host.docker.internal:8001/api/v1/bhxh `
  --token-env BHXH_API_TOKEN `
  --param from_date=2020-01-01 --param page_size=100 `
  --vus 10 --duration 30s --target-rps 40
```

---

## 10. Viewing Performance Reports (Offline HTML)

Every job writes artifacts to `./out_reports/<job_id>/`:

- `job_config.json` (sanitized — zero tokens or passwords)
- `summary.json` (latency min/avg/P50/P95/P99/max, RPS, error rate, records/s, MB/s)
- `metrics.csv` (1-second time-series)
- `errors.jsonl` (error event log)
- `report.html` — **standalone offline HTML with inline SVG charts** (open directly in any browser with zero internet/CDN required).

To regenerate HTML from an existing report directory:

```powershell
docker exec synthetic-v2-out-out-runner-1 out-runner report --dir /data/reports/<job_id>
```

---

## 11. Generating Large Datasets (Up to 10M Rows/Dataset)

Use the memory-bounded streaming generator `generator/scripts/generate_scaled.py`:

```powershell
# 100K rows per dataset (400K total) smoke/small-scale run with validation:
.\.venv\Scripts\python.exe -B generator\scripts\generate_scaled.py `
  --target-rows 100000 --format gz --validate --output-dir output\v2_100k

# Full 10M rows per dataset (40M rows total, ~4.3 GB compressed .csv.gz + SHA-256 manifest):
.\.venv\Scripts\python.exe -B generator\scripts\generate_scaled.py `
  --target-rows 10000000 --format gz --compresslevel 3 --output-dir D:\synthetic_v2_40m
```

Key scalability properties:
- Exact target row counts (`TARGET_ROWS` per dataset).
- O(1)-memory bijective permutations for globally unique CCCD, BHXH numbers, MSISDNs, and license plates (zero in-memory 10M hash sets).
- Streaming GZIP compression + on-the-fly SHA-256 + `dataset_manifest.json`.
- Zero Ground Truth columns leaked into `src_*.csv.gz`.

---

## 12. Security & Hardening Notes

- **Static Bearer Tokens:** configured as JSON arrays via `AUTH_TOKENS`; checked in constant time across all configured tokens; duplicate `Authorization` headers rejected; tokens never logged.
- **SQL Injection Protection:** every SQL identifier (schema, table, column) is validated by strict allowlist regex + `pg_catalog` introspection and wrapped in `psycopg.sql.Identifier`; all filter/cursor/pagination values use parameterized binds.
- **Least Privilege:** API containers run as non-root `appuser` and use read-only PostgreSQL roles inside `REPEATABLE READ, READ ONLY` transactions.
- **Network Isolation:** PostgreSQL (`in_db_internal`) and optional MongoDB (`out_mongo_internal`) are on `internal: true` Docker networks with no public host ports.
- **RustFS:** private buckets by default; authenticated S3v4 path-style requests required.

---

## 13. Troubleshooting

- **API exits on startup with `SchemaValidationError`:** verify the table exists in PostgreSQL, column names and types match `config.json`, and the configured read-only DB user has `SELECT` permission.
- **`401 UNAUTHORIZED`:** check that the OUT `--token-env` value matches one element inside the IN `AUTH_TOKENS` JSON array and has length ≥ 16 ASCII characters.
- **MongoDB connection failure:** confirm OUT stack was started with `--profile mongo` and `MONGO_URI` points to `out-mongo:27017` with `?authSource=admin`.
- **Running V2 automated unit tests locally:**

```powershell
.\.venv\Scripts\python.exe -B -m pytest -v tests/v2/test_query_api_v2.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/v2/test_out_runner_v2.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/v2/test_generator_scaled_v2.py
```
