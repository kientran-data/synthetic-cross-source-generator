# Synthetic Cross-Source Identity Data Generator (Vietnam)

## 1. Project Overview

`synthetic-cross-source-generator` generates fully synthetic, configurable, reproducible Vietnamese multi-source identity datasets across four operational domains—**Social/Health Insurance (BHXH/BHYT)**, **AI Traffic Camera (ANPR) Observations**, **Mobile Telecommunications**, and **Vehicle Registrations**—with isolated ground truth, and delivers them through a Dockerized architecture separating internal Query/Batch backends behind a single authenticated **NODE Gateway** for independent **OUT Consumer** retrieval.

- **Synthetic-only:** Contains zero real personal data.
- **Ground Truth isolation:** Ground-truth files (`output/ground_truth/*.csv`) and canonical IDs (`person_id`, `vehicle_id`, `trip_id`, etc.) are never loaded into operational databases, object storage, or API responses.

---

## 2. System Architecture

```text
Synthetic Data Generator (generator/notebooks/generate.ipynb)
        |
        +-- PostgreSQL 17 (BHXH / Camera) + schema-initializer (database/init/)
        |       +-- bhxh-query-api (:8005, internal)
        |       +-- camera-query-api (:8002, internal)
        |
        +-- MinIO / S3 (Telecom / Vehicle) + storage-initializer + batch-uploader
                +-- batch-api (:8006, internal)
                       |
                  node-gateway (127.0.0.1:8088 -> :8000, single external access point)
                       |
                  out-consumer (independent CLI)
                       |
             Local Files (out_data) / Optional OUT PostgreSQL 17 (database/out_init/)
```

### Official Components

- **Source System (`docker-compose.gateway.yml`):** `postgres`, `schema-initializer`, `bhxh-query-api`, `camera-query-api`, `object-storage` (MinIO), `storage-initializer`, `batch-api`, `node-gateway`, and operator CLI `batch-uploader` (`--profile tools`). Uses 5 isolated Docker networks (`gateway_edge` + 4 `internal: true` networks); only `node-gateway` publishes a host port.
- **OUT System (`docker-compose.out.yml`, optional `docker-compose.out.edge.yml`):** Independent `out-consumer` CLI (`--profile cli`) and optional `out-postgres` + `out-schema-initializer` (`--profile persistence`). Connects exclusively to `node-gateway` using only the external Bearer token.

---

## 3. Prerequisites

- **Docker Engine / Docker Desktop** with **Docker Compose v2**.
- **Python 3.11+** (tested on Python 3.13) with Jupyter for running the generator and Camera CSV loader notebooks:
  ```bash
  python -m venv .venv
  pip install pandas numpy "psycopg[binary]" python-dotenv jupyter
  ```
- **PostgreSQL `psql` client** (or `docker exec` into `postgres`) for manual BHXH CSV `COPY` loading.

---

## 4. Environment Configuration

Copy `.env.example` to a local operator environment file (for example `.env.delivery.local` or `.env`) and replace **every `CHANGE_ME_*` placeholder** with strong unique secrets:

```bash
cp .env.example .env.delivery.local
```

Key requirements:
- **PostgreSQL reader passwords** (`BHXH_DB_READER_PASSWORD`, `CAMERA_DB_READER_PASSWORD`): minimum 12 characters.
- **Bearer tokens** (`NODE_GATEWAY_BEARER_TOKEN`, `BHXH_API_BEARER_TOKEN`, `CAMERA_QUERY_V2_BEARER_TOKEN`, `BATCH_API_BEARER_TOKEN`): minimum 32 RFC 6750 ASCII characters, **distinct per service**.
- **OUT token** (`OUT_GATEWAY_BEARER_TOKEN`): matches `NODE_GATEWAY_BEARER_TOKEN` only (never pass internal backend, source DB, or S3 credentials to OUT).
- **Never commit** `.env`, `.env.delivery.local`, or real secrets to Git.

---

## 5. Data Generation

1. Open `generator/notebooks/generate.ipynb` in Jupyter or VS Code.
2. Review/adjust `USER_CONFIG` in **Cell 01** (default: `50_000` persons, `50_000` vehicles, `50_000` camera observations, `seed=42`).
3. Run **Cells 01 → 20** sequentially.
4. Generated CSVs (UTF-8 with BOM) are written atomically to:
   - `output/sources/`: `src_social_insurance.csv` (26 cols), `src_camera_observation.csv` (21 cols), `src_telecom_customers.csv` (32 cols), `src_vehicle_registrations.csv` (28 cols).
   - `output/ground_truth/`: 8 ground-truth CSVs (keep strictly off operational systems).

---

## 6. Source System Deployment

Validate configuration and start the Source System stack:

```bash
docker compose --env-file .env.delivery.local -p synthetic-delivery -f docker-compose.gateway.yml config --quiet
docker compose --env-file .env.delivery.local -p synthetic-delivery -f docker-compose.gateway.yml up -d --build
docker compose --env-file .env.delivery.local -p synthetic-delivery -f docker-compose.gateway.yml ps -a
```

Startup automatically executes:
- `schema-initializer`: applies `database/init/001_social_insurance.sql` and `database/init/002_camera_observations.sql`, validates columns and all 8 indexes, and configures least-privilege `bhxh_query_ro` / `camera_query_ro` roles.
- `storage-initializer`: creates private `telecom-batches` and `vehicle-batches` buckets on MinIO and configures scoped uploader/reader IAM accounts.

Automatic CSV import is disabled by design; load data manually in Steps 7 and 8.

---

## 7. PostgreSQL Data Loading

### BHXH (`output/sources/src_social_insurance.csv`)
Load via explicit-column client-side `COPY FROM STDIN`:

```bash
docker exec -i synthetic-delivery-postgres-1 psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c \
  "\copy public.social_insurance (insurance_start_date, medical_facility_code, initial_care_facility, insurance_agency_name, full_name, date_of_birth, gender, insurance_number, health_insurance_number, ethnicity, residence_commune, residence_province, residence_commune_old, residence_district_old, residence_province_old, residence_commune_new, residence_province_new, residence_address_old, residence_address_new, identity_document_number, identity_document_type, nationality, insurance_salary, occupation, employer_name, employer_tax_token) FROM STDIN WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')" \
  < output/sources/src_social_insurance.csv
```

### Camera AI (`output/sources/src_camera_observation.csv`)
Run `database/loaders/load_camera_observation.ipynb` or `psql \copy` inside a transaction with `SET LOCAL DateStyle TO 'ISO, DMY'; SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh';`:

```bash
{
  printf "BEGIN;\nSET LOCAL DateStyle TO 'ISO, DMY';\nSET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh';\n"
  printf "\\copy public.camera_observations (observation_id, camera_id, location_code, camera_name, road_name, province_name, latitude, longitude, observed_at, detected_plate_number, detected_plate_color, detected_vehicle_type, confidence_score, speed_kph, lane_number, image_snapshot_path, observation_direction, camera_location_address, camera_managing_agency, source_updated_at, plate_crop_image_path) FROM STDIN WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')\n"
  cat output/sources/src_camera_observation.csv
  printf "\n\\.\nCOMMIT;\n"
} | docker exec -i synthetic-delivery-postgres-1 psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"
```

---

## 8. S3 Batch Publishing

Publish Telecom and Vehicle source CSVs as immutable SHA-256-verified batches to MinIO using the operator CLI:

```bash
docker compose --env-file .env.delivery.local -p synthetic-delivery -f docker-compose.gateway.yml \
  --profile tools run --rm batch-uploader upload --dataset telecom

docker compose --env-file .env.delivery.local -p synthetic-delivery -f docker-compose.gateway.yml \
  --profile tools run --rm batch-uploader upload --dataset vehicle
```

---

## 9. API Access

All external access goes exclusively through **NODE Gateway** (`http://127.0.0.1:8088` locally; terminate TLS at an external reverse proxy/load balancer for remote deployments):

| Method & Route | Auth | Purpose |
|---|---|---|
| `GET /live` | None | Gateway liveness check |
| `GET /health` | None | Aggregated readiness (`bhxh`, `camera`, `batch`) |
| `GET /api/v1/bhxh` | Bearer | Paginated BHXH query (`from_date`, `to_date`, `province`, `page`, `page_size`) |
| `GET /api/v1/camera/observations` | Bearer | Paginated Camera query (`camera_id`, `road_name`, `observed_at_from`, `observed_at_to`, `page`, `page_size`) |
| `GET /api/v1/batches/{dataset}` | Bearer | List published batches (`telecom` \| `vehicle`) |
| `GET /api/v1/batches/{dataset}/{batch_id}` | Bearer | Batch manifest metadata & SHA-256 |
| `GET /api/v1/batches/{dataset}/{batch_id}/download` | Bearer | Streaming CSV download with `X-Content-SHA256` |

Example requests:

```bash
curl -sf http://127.0.0.1:8088/health

curl -sf -H "Authorization: Bearer $NODE_GATEWAY_BEARER_TOKEN" \
  "http://127.0.0.1:8088/api/v1/bhxh?from_date=2026-01-01&to_date=2026-09-30&page=1&page_size=100"

curl -sf -H "Authorization: Bearer $NODE_GATEWAY_BEARER_TOKEN" \
  "http://127.0.0.1:8088/api/v1/camera/observations?observed_at_from=2026-10-20&observed_at_to=2026-10-26&page=1&page_size=100"

curl -sf -H "Authorization: Bearer $NODE_GATEWAY_BEARER_TOKEN" \
  "http://127.0.0.1:8088/api/v1/batches/telecom"
```

---

## 10. OUT Consumer Usage

### File-Only Mode (Default — No OUT Database Required)
For same-host Docker execution through `gateway_edge` (for remote hosts, omit `-f docker-compose.out.edge.yml` and set `OUT_GATEWAY_URL=https://<gateway-host>`):

```bash
docker compose --env-file .env.delivery.local -p synthetic-out \
  -f docker-compose.out.yml -f docker-compose.out.edge.yml \
  --profile cli run --rm out-consumer health

docker compose --env-file .env.delivery.local -p synthetic-out \
  -f docker-compose.out.yml -f docker-compose.out.edge.yml \
  --profile cli run --rm out-consumer query bhxh --from-date 2010-01-01 --to-date 2026-12-31 --page-size 100

docker compose --env-file .env.delivery.local -p synthetic-out \
  -f docker-compose.out.yml -f docker-compose.out.edge.yml \
  --profile cli run --rm out-consumer query camera --observed-at-from 2026-10-19T00:00:00Z --observed-at-to 2026-10-27T00:00:00Z --page-size 100

docker compose --env-file .env.delivery.local -p synthetic-out \
  -f docker-compose.out.yml -f docker-compose.out.edge.yml \
  --profile cli run --rm out-consumer batches download --dataset telecom --all

docker compose --env-file .env.delivery.local -p synthetic-out \
  -f docker-compose.out.yml -f docker-compose.out.edge.yml \
  --profile cli run --rm out-consumer batches download --dataset vehicle --all
```

### Optional Independent OUT PostgreSQL Persistence
Start `out-postgres` and `out-schema-initializer` (applies `database/out_init/001..005.sql`), then persist downloaded artifacts:

```bash
docker compose --env-file .env.delivery.local -p synthetic-out \
  -f docker-compose.out.yml --profile persistence up -d

docker compose --env-file .env.delivery.local -p synthetic-out \
  -f docker-compose.out.yml --profile cli --profile persistence run --rm \
  -e OUT_PERSISTENCE_ENABLED=true out-consumer persist --dataset telecom --batch-id <batch_uuid>
```
