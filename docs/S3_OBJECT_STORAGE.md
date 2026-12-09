---
title: S3-Compatible Object Storage & Manual Batch Publication Guide
status: current
last_verified: 2026-12-09
scope: STEP-10 (Private MinIO Storage, Bucket Initializer & Operator Batch Uploader)
---

# S3-Compatible Object Storage (`STEP-10`)

Private S3-compatible object storage pipeline for immutable **Telecom** (`src_telecom_customers.csv`) and **Vehicle Registration** (`src_vehicle_registrations.csv`) batch CSV delivery.

> [!IMPORTANT]
> - **Automatic dataset generation and automatic CSV upload are DISABLED.** Buckets start empty and are populated explicitly by an operator using `batch-uploader`.
> - **Registry availability note:** MinIO removed public images from Docker Hub and restricted/froze community releases on Quay.io in late 2025/2026. [`docker-compose.gateway.yml`](../docker-compose.gateway.yml) pins `quay.io/minio/minio:RELEASE.2025-04-22T22-12-26Z` and `quay.io/minio/mc:RELEASE.2025-04-16T18-13-26Z` with `MINIO_IMAGE` / `MINIO_MC_IMAGE` overrides for internal mirrors, while `batch-api` and `batch-uploader` use standard `boto3` S3 APIs configurable for any external S3-compatible provider via `S3_ENDPOINT_URL`.
> - **Runtime verification is deferred to STEP-14.**

---

## 1. Storage Architecture & Private Network Isolation

- **Service:** `object-storage` (MinIO server, internal ports `9000` S3 API / `9001` console — **neither port is published to the host**).
- **Persistent storage:** Named Docker volume `object_storage_data:/data` (independent of PostgreSQL `postgres_data` and MongoDB `mongo_data`).
- **Network:** Attached **only** to `storage_internal` (`internal: true`). Neither `node-gateway` nor future `OUT` consumers can join `storage_internal`.
- **Private buckets:** `telecom-batches` and `vehicle-batches` are enforced with `anonymous set none` (zero anonymous downloads, zero public bucket policies).

---

## 2. One-Shot Storage Initializer (`services/storage_initializer/`)

- **Image:** Pinned MinIO Client (`quay.io/minio/mc:RELEASE.2025-04-16T18-13-26Z`), `restart: "no"`, hardened (`read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, `tmpfs /tmp`).
- **Execution sequence:**
  1. Waits for `object-storage` readiness (`mc ready local`) with bounded retries (`STORAGE_INIT_MAX_RETRIES=20`, delay `2s`).
  2. Creates `telecom-batches` and `vehicle-batches` idempotently (`mc mb --ignore-existing`) and enforces `anonymous set none`.
  3. Creates least-privilege IAM policies (`batch-uploader-policy`, `batch-reader-policy`).
  4. Creates restricted IAM users (`S3_UPLOADER_ACCESS_KEY`, `S3_READER_ACCESS_KEY`) **only if missing** (never rotates existing passwords automatically).
  5. Attaches policies and verifies both buckets exist and remain private.
  6. Exits `0` cleanly without deleting buckets or existing objects.

---

## 3. Storage Credential & Permission Boundaries

| Credential Category | Used By | Allowed S3 Actions | Prohibited Actions |
|---|---|---|---|
| **Storage Admin** (`S3_ADMIN_ACCESS_KEY` / `S3_ADMIN_SECRET_KEY`) | `object-storage`, `storage-initializer` ONLY | Full MinIO bucket/policy/user administration | Never passed to `batch-api`, `batch-uploader`, `node-gateway`, or `OUT` |
| **Batch Uploader** (`S3_UPLOADER_ACCESS_KEY` / `S3_UPLOADER_SECRET_KEY`) | Manual `batch-uploader` ONLY | `s3:ListBucket` on both dataset buckets; `s3:PutObject`, `s3:GetObject`, `s3:AbortMultipartUpload`, `s3:ListMultipartUploadParts` on `batches/*` and `manifests/*` | No `s3:DeleteObject`, no bucket/user/policy administration |
| **Batch API Reader** (`S3_READER_ACCESS_KEY` / `S3_READER_SECRET_KEY`) | `batch-api` ONLY | `s3:ListBucket` on both dataset buckets; `s3:GetObject` on `batches/*` and `manifests/*` | No `s3:PutObject`, no `s3:DeleteObject`, no admin actions |

---

## 4. Object Layout & Batch Manifest Contract

Approved source datasets only (no Ground Truth columns or datasets):

| Dataset | Bucket | Approved Source File | Verified Columns |
|---|---|---|---|
| `telecom` | `telecom-batches` | `output/sources/src_telecom_customers.csv` | `32` (1 row / SIM subscription) |
| `vehicle` | `vehicle-batches` | `output/sources/src_vehicle_registrations.csv` | `28` (1 row / vehicle registration) |

Immutable object layout inside each bucket:
- Raw CSV bytes (preserving exact UTF-8 BOM, headers, Vietnamese Unicode, leading zeros, line endings): `batches/{batch_id}/data.csv`
- Metadata manifest (published **last**): `manifests/{batch_id}.json`

Illustrative manifest schema (`schema_version = 1`):

```json
{
  "schema_version": 1,
  "batch_id": "00000000-0000-4000-8000-000000000001",
  "dataset": "telecom",
  "filename": "src_telecom_customers.csv",
  "format": "csv",
  "content_type": "text/csv",
  "size_bytes": 24716839,
  "row_count": 32432,
  "column_count": 32,
  "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "created_at": "2026-12-09T08:00:00Z"
}
```

### Two-Phase Publication & Incomplete Upload Handling
1. Stream-validate exact CSV header and row column counts (CSV-aware parser; excludes header from `row_count`) and compute exact raw-byte `sha256` + `size_bytes` without loading the file into RAM.
2. Generate new UUIDv4 `batch_id` and check `head_object` for collisions (never overwrites an existing batch).
3. Stream-upload raw bytes (`upload_fileobj` with multipart transfer) to `batches/{batch_id}/data.csv`.
4. Verify uploaded object via `head_object` (`ContentLength == size_bytes`).
5. Publish `manifests/{batch_id}.json` **last**.

If upload fails before step 5, **no manifest is written**, so `batch-api` never exposes the incomplete upload. Orphaned partial objects are never deleted automatically during recovery (operators may inspect and clean orphaned keys outside `manifests/` manually using admin credentials if desired).

---

## 5. Manual Operator CSV Upload Commands

`batch-uploader` is configured under Compose profile `tools` (never starts on `docker compose up -d`) and mounts **only** the two approved source CSV files read-only (never `output/ground_truth/` or repo root).

### Publish Telecom Source CSV
```bash
docker compose -f docker-compose.gateway.yml --profile tools run --rm batch-uploader upload --dataset telecom
```

### Publish Vehicle Registration Source CSV
```bash
docker compose -f docker-compose.gateway.yml --profile tools run --rm batch-uploader upload --dataset vehicle
```

Newly generated CSV files in `output/sources/` can be published repeatedly using these commands without rebuilding `object-storage`, `batch-api`, or `node-gateway`; each run publishes a new immutable `batch_id` without overwriting previous batches.
