---
title: OUT Consumer CLI Architecture & Operations Guide
status: current
last_verified: 2026-12-09
scope: STEP-12 (Independent External Consumer via NODE Gateway)
---

# OUT Consumer (`services/out_consumer/`)

Independent Python 3.13 CLI application enabling external data recipients (`OUT`) to retrieve all four synthetic Vietnamese datasets (**BHXH**, **AI Camera**, **Telecom**, **Vehicle Registration**) **exclusively through `node-gateway`**, with atomic local file output, `SHA-256` integrity verification, and optional independent receiver database persistence.

> [!IMPORTANT]
> - **Gateway-only boundary:** `OUT` has **zero** access to Source PostgreSQL, MinIO/S3, internal backend APIs (`bhxh-query-api`, `camera-query-api`, `batch-api`), or internal backend tokens. It uses **only** `OUT_GATEWAY_URL` and `OUT_GATEWAY_BEARER_TOKEN`.
> - **No `boto3`, no scheduler, no Web UI, no Kafka, no automatic startup retrieval.**
> - **Synthetic PII notice:** Downloaded/exported files in `out_data/` contain source-level synthetic personal data and are excluded from Git (`.gitignore`) and Docker build contexts (`.dockerignore`); protect `out_data/` with appropriate host filesystem permissions.
> - **Runtime verification is deferred to STEP-14.**

---

## 1. Architecture & Isolation

```mermaid
flowchart LR
    OUT["OUT Consumer CLI\n(services/out_consumer)\nToken: OUT_GATEWAY_BEARER_TOKEN"] -->|"HTTPS / Local HTTP\n/api/v1/bhxh\n/api/v1/camera/observations\n/api/v1/batches/*"| GW["node-gateway (:8088 -> :8000)"]
    OUT -->|"Atomic .part -> final"| FS["out_data/\n(JSONL / CSV + manifest.json)"]
    OUT -.->|"Optional (OUT_PERSISTENCE_ENABLED=true)\nout_database_internal ONLY"| OUTDB["out-postgres (:5432, private)\nvolume: out_postgres_data"]
```

- **Dependencies (`requirements.txt`):** `httpx==0.28.1`, `psycopg[binary]==3.2.6` (used only when `OUT_PERSISTENCE_ENABLED=true`).
- **Transport security:** `verify=True`, `follow_redirects=False`, `trust_env=False`. Remote non-local `OUT_GATEWAY_URL` must use `https://` unless `OUT_ALLOW_INSECURE_HTTP=true` is explicitly set for an already-encrypted trusted tunnel.
- **No Source internal networks:** `out-consumer` never joins `query_internal`, `database_internal`, `batch_internal`, or `storage_internal`.

---

## 2. Deployment Modes

### A. Standalone Python CLI (any host)
Requires only `OUT_GATEWAY_URL`, `OUT_GATEWAY_BEARER_TOKEN`, and `OUT_DATA_DIR`:
```bash
export OUT_GATEWAY_URL="http://127.0.0.1:8088"
export OUT_GATEWAY_BEARER_TOKEN="<OUT_GATEWAY_BEARER_TOKEN>"
export OUT_DATA_DIR="./out_data"
python -m out_consumer health
```

### B. Docker Compose CLI ([`docker-compose.out.yml`](../docker-compose.out.yml))
- **File-only mode (default; does not start `out-postgres`, requires zero `OUT_DB_*` variables):**
  ```bash
  docker compose -f docker-compose.out.yml --profile cli run --rm out-consumer health
  ```
- **Optional persistence mode (`--profile persistence`):** See [`docs/OUT_DATABASE.md`](OUT_DATABASE.md).
- **Same-host `gateway_edge` note:** If connecting to a local Source System Gateway container by DNS name (`http://node-gateway:8000`) instead of `http://host.docker.internal:8088`, attach `out-consumer` to the external network created by `docker-compose.gateway.yml` (typically `synthetic-cross-source-generator_gateway_edge`).

---

## 3. CLI Command Reference

| Command | Gateway Endpoint | Purpose |
|---|---|---|
| `python -m out_consumer health` | `GET /health` | Check Gateway readiness without credentials |
| `python -m out_consumer query bhxh --from-date ... [--to-date ...] [--province ...] [--page-size 100] [--persist]` | `GET /api/v1/bhxh` | Paginated BHXH JSONL export (26 fields) |
| `python -m out_consumer query camera --road-name ... [--camera-id ...] [--observed-at-from ...] [--observed-at-to ...] [--page-size 100] [--persist]` | `GET /api/v1/camera/observations` | Paginated Camera JSONL export (21 fields) |
| `python -m out_consumer batches list --dataset {telecom,vehicle} [--page-size 50] [--continuation-token ...] [--all-pages]` | `GET /api/v1/batches/{dataset}` | Cursor-paginated batch listing |
| `python -m out_consumer batches metadata --dataset {telecom,vehicle} --batch-id <uuid>` | `GET /api/v1/batches/{dataset}/{batch_id}` | Fetch validated batch manifest |
| `python -m out_consumer batches download --dataset {telecom,vehicle} (--batch-id <uuid> \| --all) [--persist]` | `GET /api/v1/batches/{dataset}/{batch_id}/download` | Streaming CSV download + SHA-256 verification |
| `python -m out_consumer persist --dataset {bhxh,camera,telecom,vehicle} (--run-id <uuid> \| --batch-id <uuid>)` | *(local DB only)* | Import an already-verified local export/batch into `out-postgres` |
| `python -m out_consumer init-db` | *(local DB only)* | Initialize/validate independent `out-postgres` schema |

---

## 4. Pagination, Streaming, Integrity & Retries

- **Automatic Query Pagination (`query_consumer.py`):**
  - Default `page_size=100`; iterates `page=1..N` until `has_next=false`, bounded by `OUT_MAX_PAGES` (`10000`) and `OUT_MAX_RECORDS` (`1000000`).
  - Validates exact `page`, `page_size`, `count == len(data)`, stable `total_records`/`total_pages` across pages, exact 26/21 source columns, zero Ground Truth columns, and bounded-memory duplicate key detection.
  - Note: Multiple paginated HTTP requests do **not** share a single PostgreSQL snapshot; if source totals shift mid-export, OUT aborts without finalizing an incomplete file.
- **Streaming Batch Downloads (`batch_consumer.py`):**
  - Fetches & validates remote manifest first, streams raw bytes (`64 KiB` chunks) into `.part` without decoding/re-encoding (preserving UTF-8 BOM, Vietnamese Unicode, leading zeros, and line endings), computes incremental `SHA-256` and exact byte count, verifies against manifest `size_bytes`, manifest `sha256`, and `X-Content-SHA256`, then atomically renames `.part` → `data.csv` and writes `manifest.json` last.
  - Reuses an existing `data.csv` only if both size and `SHA-256` match; refuses to overwrite conflicting files.
  - Retries restart from scratch (HTTP `Range` / resumable downloads are out of scope).
- **Retry & Timeout Policy (`gateway_client.py`):**
  - Separate timeouts: `OUT_QUERY_TIMEOUT=15s`, `OUT_METADATA_TIMEOUT=15s`, `OUT_DOWNLOAD_READ_TIMEOUT=60s`, `OUT_DOWNLOAD_TOTAL_TIMEOUT=1800s`.
  - Bounded exponential-backoff retries (`OUT_MAX_RETRIES=3`) apply **only** to transient network errors and HTTP `502`/`503`/`504` — never `400`/`401`/`404`/`422`.
  - Logs only safe operational fields (dataset, run/batch ID, counts, bytes, duration, status, error code) — never tokens, passwords, full filter URLs, or source rows.

---

## 5. Local Output Structure

```text
out_data/
├── bhxh/<run_id>/
│   ├── data.jsonl        # UTF-8 JSONL, 1 record/line (exact 26 fields)
│   └── manifest.json     # run_id, dataset, filters, timestamps, counts, sha256, status
├── camera/<run_id>/
│   ├── data.jsonl        # UTF-8 JSONL, 1 record/line (exact 21 fields, UTC ISO-8601)
│   └── manifest.json
├── telecom/<batch_id>/
│   ├── data.csv          # Exact verified source CSV bytes (UTF-8 BOM preserved)
│   └── manifest.json     # Remote manifest + verified_sha256, verified_size_bytes, status
└── vehicle/<batch_id>/
    ├── data.csv
    └── manifest.json
```

---

## 6. End-to-End 10-Step Operator Workflow

1. **Start Source System:** `docker compose -f docker-compose.gateway.yml up -d`
2. **Manually load BHXH & Camera source data** into source PostgreSQL (see [`docs/SCHEMA_INITIALIZATION.md`](SCHEMA_INITIALIZATION.md)).
3. **Manually publish Telecom & Vehicle CSV batches:**
   ```bash
   docker compose -f docker-compose.gateway.yml --profile tools run --rm batch-uploader upload --dataset telecom
   docker compose -f docker-compose.gateway.yml --profile tools run --rm batch-uploader upload --dataset vehicle
   ```
4. **Configure OUT** (`OUT_GATEWAY_URL=http://127.0.0.1:8088`, `OUT_GATEWAY_BEARER_TOKEN=<EXTERNAL_GATEWAY_TOKEN>`).
5. **Retrieve BHXH:**
   ```bash
   python -m out_consumer query bhxh --from-date 2025-01-01 --to-date 2026-12-31 --page-size 100
   ```
6. **Retrieve Camera:**
   ```bash
   python -m out_consumer query camera --road-name "Đại lộ Mai Chí Thọ" --observed-at-from 2026-10-20 --observed-at-to 2026-10-26 --page-size 100
   ```
7. **Download Telecom batch:**
   ```bash
   python -m out_consumer batches list --dataset telecom
   python -m out_consumer batches download --dataset telecom --batch-id <telecom_batch_uuid>
   ```
8. **Download Vehicle batch:**
   ```bash
   python -m out_consumer batches list --dataset vehicle
   python -m out_consumer batches download --dataset vehicle --batch-id <vehicle_batch_uuid>
   ```
9. **Verify local checksums:** Inspect `manifest.json` (`sha256` / `verified_sha256`) or run `sha256sum` / `Get-FileHash -Algorithm SHA256`.
10. **Optionally persist verified outputs into independent OUT PostgreSQL:** See [`docs/OUT_DATABASE.md`](OUT_DATABASE.md).
