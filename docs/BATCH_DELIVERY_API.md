---
title: Batch Delivery API Specification & End-to-End Workflow
status: current
last_verified: 2026-12-09
scope: STEP-11 (Batch Delivery API + NODE Gateway Streaming Proxy)
---

# Batch Delivery API (`services/batch_api/` + `services/node_gateway/`)

Read-only FastAPI service (`batch-api`, internal port `8006`) and dedicated NODE Gateway streaming proxy exposing immutable **Telecom** and **Vehicle Registration** CSV batches exclusively through `node-gateway` (`127.0.0.1:8088`).

> [!IMPORTANT]
> - **All external access passes through `node-gateway`:** `OUT` never receives direct S3 URLs, presigned URLs, HTTP redirects to MinIO, or S3 credentials.
> - **Data flow:** `object-storage (S3) -> batch-api (:8006) -> node-gateway (:8000 / host 127.0.0.1:8088) -> OUT`.
> - **Status:** Implementation complete (`STEP-11`); comprehensive runtime, streaming, and large-file verification are deferred to **STEP-14**.

---

## 1. Public & Internal Route Mapping

| Public NODE Gateway Route | Internal Batch API Target (`batch_internal`) | Auth (External → Internal) | Proxy Mode |
|---|---|---|---|
| `GET /api/v1/batches/{dataset}` | `http://batch-api:8006/api/v1/batches/{dataset}` | `NODE_GATEWAY_BEARER_TOKEN` → `BATCH_API_BEARER_TOKEN` | Bounded JSON (`10 MiB`, `15s` deadline) |
| `GET /api/v1/batches/{dataset}/{batch_id}` | `http://batch-api:8006/api/v1/batches/{dataset}/{batch_id}` | `NODE_GATEWAY_BEARER_TOKEN` → `BATCH_API_BEARER_TOKEN` | Bounded JSON (`10 MiB`, `15s` deadline) |
| `GET /api/v1/batches/{dataset}/{batch_id}/download` | `http://batch-api:8006/api/v1/batches/{dataset}/{batch_id}/download` | `NODE_GATEWAY_BEARER_TOKEN` → `BATCH_API_BEARER_TOKEN` | **Dedicated raw-byte streaming proxy** (`64 KiB` chunks, `1800s` total timeout, no `10 MiB` JSON cap) |

- Supported `dataset` enum: `telecom`, `vehicle` (any other value returns `422 VALIDATION_ERROR`).
- `batch_id`: strict lowercase UUIDv4 format (`422 VALIDATION_ERROR` otherwise).
- Internal Batch API probes: `GET /live` (no S3 call), `GET /health` (bounded `MaxKeys=1` listing on both buckets; empty bucket is `ready`).

---

## 2. Batch Listing API (Cursor Pagination)

`GET /api/v1/batches/{dataset}?page_size=50&continuation_token=<opaque>`

- `page_size`: integer `1..100`, default `50`.
- `continuation_token`: optional opaque cursor scoped to the selected dataset (cross-dataset or malformed tokens return `422 VALIDATION_ERROR`).
- **Cursor pagination vs. Query API pagination:** Unlike BHXH/Camera SQL endpoints (`page` / `total_records` / `total_pages`), S3 object listing uses bounded cursor pagination (`has_next` / `next_token`) so listing never scans an entire bucket or fabricates `total_records`.
- Empty buckets return `HTTP 200` with `count: 0`, `has_next: false`, `next_token: null`, `data: []`.

Illustrative response:

```json
{
  "dataset": "telecom",
  "count": 1,
  "has_next": false,
  "next_token": null,
  "data": [
    {
      "batch_id": "00000000-0000-4000-8000-000000000001",
      "filename": "src_telecom_customers.csv",
      "format": "csv",
      "size_bytes": 24716839,
      "row_count": 32432,
      "column_count": 32,
      "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
      "created_at": "2026-12-09T08:00:00Z"
    }
  ]
}
```

---

## 3. Batch Metadata API

`GET /api/v1/batches/{dataset}/{batch_id}`

- Reads `manifests/{batch_id}.json`, verifies manifest schema/dataset/batch identity, and runs `head_object` on `batches/{batch_id}/data.csv` to verify existence and exact `size_bytes`.
- Returns `404 BATCH_NOT_FOUND` when no published manifest exists, or `503 BATCH_METADATA_INCONSISTENT` if manifest and CSV object disagree.

---

## 4. Streaming Download API & Resource Safety (`GW-001` & `GW-002`)

`GET /api/v1/batches/{dataset}/{batch_id}/download`

- **Response headers:**
  - `Content-Type: text/csv`
  - `Content-Disposition: attachment; filename="src_telecom_customers.csv"` (or `src_vehicle_registrations.csv`)
  - `Content-Length: <exact size_bytes>`
  - `X-Content-SHA256: <64-char lowercase hex sha256>`
  - `Cache-Control: no-store`
  - `Content-Encoding: identity`
- **Resolving `GW-001` & `GW-002`:**
  - `batch-api` streams directly from `boto3` S3 `StreamingBody.iter_chunks(65536)` via FastAPI `StreamingResponse` (synchronous route offloaded to threadpool; `body.close()` guaranteed in `finally`).
  - `node-gateway` uses a **dedicated streaming `httpx.AsyncClient`** (`send(req, stream=True)` + `aiter_raw(65536)`) with **no 10 MiB JSON buffering limit** (`GW-001`), bounded download concurrency (`NODE_BATCH_MAX_CONCURRENT_DOWNLOADS=10`), and dedicated download timeouts (`NODE_BATCH_CONNECT_TIMEOUT=5s`, `NODE_BATCH_READ_TIMEOUT=60s`, overall `NODE_BATCH_TOTAL_TIMEOUT=1800s` enforced across the entire streamed lifetime — `GW-002`).
  - Upstream responses and concurrency semaphore slots are always released in `finally` on completion, timeout, upstream drop, or client disconnect.
  - Failures before headers return standard sanitized JSON errors; mid-stream failures terminate the stream cleanly without appending JSON error text into CSV bytes.

---

## 5. Standardized Batch Error Codes

| HTTP Status | `detail.code` | Cause |
|---|---|---|
| `401` | `UNAUTHORIZED` | Missing/invalid/duplicate Bearer token |
| `404` | `BATCH_NOT_FOUND` | No published manifest for `(dataset, batch_id)` |
| `422` | `VALIDATION_ERROR` | Invalid dataset, UUID, `page_size`, `continuation_token`, or unexpected params |
| `502` | `UPSTREAM_AUTH_ERROR` / `UPSTREAM_ERROR` | Gateway upstream auth mismatch or invalid response |
| `503` | `STORAGE_UNAVAILABLE` | S3 storage unreachable or read failure |
| `503` | `STORAGE_TIMEOUT` | S3 connect/read timeout |
| `503` | `BATCH_METADATA_INCONSISTENT` | Corrupt manifest or CSV size mismatch |
| `503` | `UPSTREAM_UNAVAILABLE` | Batch API unreachable or download concurrency limit reached |
| `504` | `UPSTREAM_TIMEOUT` | Batch API exceeded Gateway timeout |
| `500` | `INTERNAL_ERROR` | Unexpected sanitized error |

---

## 6. End-to-End Operator & Consumer Workflow

1. **Start secure delivery stack:**
   ```bash
   docker compose -f docker-compose.gateway.yml up -d
   ```
2. **Manually publish Telecom CSV:**
   ```bash
   docker compose -f docker-compose.gateway.yml --profile tools run --rm batch-uploader upload --dataset telecom
   ```
3. **Manually publish Vehicle CSV:**
   ```bash
   docker compose -f docker-compose.gateway.yml --profile tools run --rm batch-uploader upload --dataset vehicle
   ```
4. **List available batches through NODE Gateway:**
   ```bash
   curl \
     -H "Authorization: Bearer <NODE_GATEWAY_TOKEN>" \
     "http://127.0.0.1:8088/api/v1/batches/telecom"
   ```
5. **Retrieve batch metadata:**
   ```bash
   curl \
     -H "Authorization: Bearer <NODE_GATEWAY_TOKEN>" \
     "http://127.0.0.1:8088/api/v1/batches/vehicle/<batch_id>"
   ```
6. **Download the selected CSV through NODE Gateway:**
   ```bash
   curl --fail -D vehicle_headers.txt \
     -H "Authorization: Bearer <NODE_GATEWAY_TOKEN>" \
     -o vehicle.csv \
     "http://127.0.0.1:8088/api/v1/batches/vehicle/<batch_id>/download"
   ```
7. **Verify SHA-256 integrity checksum locally** (compare against `X-Content-SHA256` header and manifest `sha256`; reject if mismatched):
   - **Linux / Git Bash:**
     ```bash
     sha256sum vehicle.csv
     ```
   - **Windows PowerShell:**
     ```powershell
     (Get-FileHash -Algorithm SHA256 .\vehicle.csv).Hash.ToLower()
     ```
   *(Note: SHA-256 confirms byte integrity against published metadata, not independent cryptographic authenticity outside authenticated transport.)*

---

## 7. Known Limitations

- **Complete downloads only:** HTTP `Range` and resumable partial downloads are not implemented in this phase.
- **No direct S3/presigned bypass:** All downloads stream through `batch-api` and `node-gateway` by security design.
- **Runtime & streaming benchmarks deferred:** Live multi-container streaming tests, disconnect cleanup tests, and large-file throughput measurements are deferred to **STEP-14**.
