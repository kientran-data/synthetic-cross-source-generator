---
title: Data Contracts
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Data Contracts

Authoritative interface specifications for all **12 generated CSV datasets**, **3 PostgreSQL tables**, **2 MongoDB collections**, and **4 FastAPI HTTP microservices** (`CODE-VERIFIED` and `ARTIFACT-OBSERVED`).

---

## 1. Universal Formatting & Typing Rules (`CODE-VERIFIED`)

1. **CSV Encoding:** UTF-8 with BOM (`utf-8-sig`), comma-delimited, header row required.
2. **String-Typed Numeric Identifiers (CRITICAL):** Never parse these columns as integers/floats (leading zeros will be stripped):
   - `identity_document_number`, `national_id`, `owner_document_number` (12 digits, e.g., `"001..."`)
   - `phone_number`, `msisdn`, `contact_phone` (10 digits starting with `"0"`)
   - `insurance_number` (10 digits), `health_insurance_number` (10 digits or 15 alphanumeric chars)
   - `medical_facility_code` (5 digits), `employer_tax_token` (10 digits), `place_of_origin_code` / `birth_province_code` (3 digits), `plate_code` (2 digits), `sim_serial` (19 digits), `imsi` (15 digits)
3. **License Plates:** Uppercase alphanumeric only (`^[A-Z0-9]+$`), no hyphens, dots, or spaces (e.g., `30A12345`, `73SV41485`).
4. **Dates vs. Datetimes:**
   - Pure dates (`DATE`): ISO `YYYY-MM-DD` (e.g., `1973-02-12`).
   - Exported & Lookup API datetimes: `DD-MM-YYYY HH:MM:SS` in Vietnam time (`UTC+7`, no timezone suffix, no `T`, no milliseconds).
   - PostgreSQL `TIMESTAMPTZ`: Loaded with `DateStyle = 'ISO, DMY'` and `TIME ZONE 'Asia/Ho_Chi_Minh'`.
   - MongoDB `Date`: Timezone-aware UTC BSON datetime.
5. **Ground Truth Isolation:** Operational sources (`output/sources/*.csv`) and all HTTP APIs must **never** include `person_id`, `vehicle_id`, `registered_owner_person_id`, `trip_id`, `insurance_record_id`, or `source_row_index`.

---

## 2. Operational Source CSV Contracts (`output/sources/`)

| Dataset Path | Granularity | Cols | Observed Rows (50K Run) | Primary / Candidate Key(s) | Logical Foreign Keys | Nullable Columns |
|---|---|---:|---:|---|---|---|
| `output/sources/src_social_insurance.csv` | 1 row / BHXH episode | 26 | 42,099 | Composite `(insurance_number, insurance_start_date, employer_tax_token)` *(no explicit PK column)* | `identity_document_number` → Person | None |
| `output/sources/src_telecom_customers.csv` | 1 row / SIM subscription | 32 | 32,432 | `sub_id` (unique), `msisdn` (unique), `contract_id` (unique), `sim_serial` (unique), `imsi` (unique) | `identity_document_number` → Person; `customer_id` → Customer | `document_expiry_date` (null when issued at age ≥58) |
| `output/sources/src_vehicle_registrations.csv` | 1 row / vehicle registration | 28 | 50,000 | `plate_number` (unique, DB PK), `vin_token` (unique), `engine_token` (unique) | `owner_document_number` → Person | None |
| `output/sources/src_camera_observation.csv` *(singular!)* | 1 row / camera passage | 21 | 50,000 | `observation_id` (unique, DB PK, Mongo `_id`) | `detected_plate_number` → `src_vehicle_registrations.plate_number`; `camera_id` → `gt_cameras.camera_id` | None |

---

## 3. Ground Truth CSV Contracts (`output/ground_truth/`)

| Dataset Path | Granularity | Cols | Observed Rows (50K Run) | Primary Key | Logical Foreign Keys | Nullable Columns |
|---|---|---:|---:|---|---|---|
| `output/ground_truth/gt_person_master.csv` | 1 row / canonical person | 40 | 50,000 | `person_id` (`identity_document_number`, `phone_number`, `email` also unique) | — | `document_expiry_date`; `residence_street_name`, `residence_house_number`, `residence_location_id`, `residence_latitude`, `residence_longitude` (null on 167 OSM fallback wards) |
| `output/ground_truth/gt_source_membership.csv` | 1 row / person | 4 | 50,000 | `person_id` | `person_id` → `gt_person_master` | None |
| `output/ground_truth/gt_vehicles.csv` | 1 row / vehicle | 8 | 50,000 | `vehicle_id` (`vin_token`, `engine_token` unique) | — | None |
| `output/ground_truth/gt_vehicle_registrations.csv` | 1 row / registration | 6 | 50,000 | `vehicle_registration_id` | `vehicle_id` → `gt_vehicles`; `registered_owner_person_id` → `gt_person_master` | `valid_to` (100% null) |
| `output/ground_truth/gt_plate_assignments.csv` | 1 row / plate | 9 | 50,000 | `plate_assignment_id` (`plate_number` unique) | `vehicle_id` → `gt_vehicles` | `valid_to` (100% null) |
| `output/ground_truth/gt_cameras.csv` | 1 row / camera | 24 | 20 | `camera_id` (`location_code` unique) | — | None |
| `output/ground_truth/gt_camera_observations.csv` *(plural!)* | 1 row / observation | 26 | 50,000 | `observation_id` | `camera_id` → `gt_cameras`; `vehicle_id` → `gt_vehicles`; `registered_owner_person_id` → `gt_person_master` | None |
| `output/ground_truth/gt_identity_matches.csv` | 1 row / `(person_id, sub_id)` in BHXH ∩ Telecom | 14 | 19,418 | `(person_id, sub_id)` | `person_id` → `gt_person_master`; `sub_id` → `src_telecom_customers`; `insurance_number` → `src_social_insurance` | None |

For every column's exact name, type, format, and generation logic, see [`DATA_DICTIONARY.md`](DATA_DICTIONARY.md).

---

## 4. PostgreSQL Table Contracts (`CODE-VERIFIED`)

### 4.1 `public.vehicle_registrations` (`load_vehicle_registration.ipynb`)
- **Columns:** Exact 28 columns of `src_vehicle_registrations.csv`.
- **Primary Key:** `plate_number TEXT PRIMARY KEY`.
- **Typed columns:** `DATE` (`owner_document_issue_date`, `registered_owner_dob`, `plate_registration_date`), `TIMESTAMPTZ` (`created_at`, `source_updated_at`), `INTEGER` (`manufacture_year`), all others `TEXT`.
- **Indexes:** Only PK on `plate_number` (⚠️ no index on `owner_document_number` or `created_at` — see `ISS-016`).

### 4.2 `public.camera_observations` (`load_camera_observation.ipynb`)
- **Columns:** Exact 21 columns of `src_camera_observation.csv` (verified in exact ordinal position by loader).
- **Primary Key:** `observation_id TEXT PRIMARY KEY`.
- **Typed columns:** `DOUBLE PRECISION` (`latitude`, `longitude`, `confidence_score`, `speed_kph`), `TIMESTAMPTZ` (`observed_at`, `source_updated_at`), `INTEGER` (`lane_number`), all others `TEXT`.
- **Indexes:**
  - `idx_camera_observations_camera_observed` on `(camera_id, observed_at DESC, observation_id ASC)` — serves `camera_query_api`.
  - `idx_camera_observations_source_updated` on `(source_updated_at ASC, observation_id ASC)` — serves `camera_publisher` keyset pagination.

### 4.3 `public.camera_publisher_state` (`services/camera_publisher/main.py`)
- **Singleton row:** `id SMALLINT PRIMARY KEY CHECK (id = 1)`.
- **Columns:** `target_url TEXT`, `requests_per_second INTEGER (1..500)`, `records_per_request INTEGER (1..100)`, `status TEXT ('idle'|'running'|'paused'|'error'|'completed')`, `cursor_updated_at TIMESTAMPTZ`, `cursor_observation_id TEXT`, `sent_count BIGINT`, `failure_count BIGINT`, `last_error TEXT`, `epoch BIGINT`, `modified_at TIMESTAMPTZ`.

---

## 5. MongoDB Collection Contracts (`services/camera_webhook_api/main.py`, `mongo` mode)

- **Database:** `${MONGO_DB:-synthetic_camera}`
- **Collection `${MONGO_COLLECTION:-camera_events}`:**
  - `_id`: string equal to `observation_id` (enforces durable uniqueness; duplicate inserts yield `BulkWriteError` code `11000`, treated as idempotent duplicates).
  - Contains all 21 `SOURCE_FIELDS` with `observed_at`, `source_updated_at`, and `received_at` stored as UTC BSON datetimes.
  - Secondary index: `idx_camera_observed_at` on `[("camera_id", 1), ("observed_at", -1)]`.
- **Collection `webhook_stats`:**
  - Singleton document `{"_id": "global", "total_requests": <int>, "duplicates": <int>}` (best-effort operational counters).

---

## 6. HTTP REST API Contracts (`CODE-VERIFIED`)

### 6.1 Vehicle Lookup API (`services/vehicle_api/main.py`, Port `8000`)
- `GET /health` → `200 {"status": "ok", "database": "connected"}` | `503`
- `GET /api/v1/vehicles` (Header: `X-API-Key` required → `401` on invalid/missing)
  - **Query params (at least one filter required → `400` if none):**
    - `plate_number` (`str`, normalized to `[A-Z0-9]+`)
    - `cccd` (`str`, exact `^\d{12}$` → `422` otherwise)
    - `created_at_from`, `created_at_to` (`YYYY-MM-DD` [end is inclusive whole VN day] or timezone-aware ISO-8601)
    - `limit` (`1..100`, default `20`), `offset` (`>= 0`, default `0`)
  - **Response (`200`):** `{"count": int, "limit": int, "offset": int, "data": [28-field vehicle rows]}` with `created_at` & `source_updated_at` formatted as `DD-MM-YYYY HH:MM:SS` (VN time).

### 6.2 Camera Query API (`services/camera_query_api/main.py`, Port `8002`)
- `GET /health` → `200 {"status": "ok", "database": "connected"}` | `503`
- `GET /api/v1/camera/observations` (Header: `X-API-Key` required → `401`)
  - **Query params:** `camera_id` (**required**, 1–128 chars), `observed_at_from`, `observed_at_to` (`YYYY-MM-DD` or TZ-aware ISO-8601), `limit` (`1..100`, default `20`), `offset` (`>= 0`, default `0`).
  - **Response (`200`):** `{"count": int, "limit": int, "offset": int, "data": [21-field observation rows]}` ordered by `observed_at DESC, observation_id ASC`, timestamps in `DD-MM-YYYY HH:MM:SS` (VN time).

### 6.3 Camera Publisher API (`services/camera_publisher/main.py`, Port `8001`)
All `/publisher/*` endpoints require header `X-Admin-Key` (`401` if invalid).
- `GET /health` (unauthenticated) → `200 {"status": "ok", "postgres": "connected"}`
- `GET /publisher/status` → state row + `target_records_per_second` + `data_source` (`ready`, `table_exists`, `columns_valid`, `total_rows`, `missing_columns`, `message`).
- `POST /publisher/config` → body `{target_url, requests_per_second (1..500), records_per_request (1..100), reset_checkpoint (bool=false)}`. Returns `409` if running or if target changes with `sent_count > 0` without `reset_checkpoint=true`; `422` if URL fails SSRF/host allowlist.
- `POST /publisher/start` → `503` if `data_source.ready == False`; `400` if no `target_url`; `409` if `completed`; `200 {"status": "running"}`.
- `POST /publisher/stop` → `200 {"status": "paused", "note": "..."}`.
- `POST /publisher/reset` → `409` if running; `200 {"status": "idle", "checkpoint": "reset"}`.
- `POST /publisher/replay` → body `{confirm: bool, target_url?: str, requests_per_second?: int, records_per_request?: int}`. Returns `400` if `confirm != true`, `503` if source or webhook unreachable, `409` if running or if webhook `/health` `storage != "mongodb"`, `200` on confirmed checkpoint reset + start.

### 6.4 Camera Webhook API (`services/camera_webhook_api/main.py`, Port `8080`)
- `GET /health` (unauthenticated) → `200 {"status": "ok", "storage": "memory"|"mongodb"}` | `503`
- `POST /api/camera/events`
  - **Headers:** `Idempotency-Key` (**required**), `Authorization: Bearer <CAMERA_WEBHOOK_BEARER_TOKEN>` (required whenever token env is non-empty → `401`).
  - **Body:** Either a single 21-field JSON object (strict exact key set = `SOURCE_FIELDS`, `Idempotency-Key == observation_id`) OR `{"events": [<1..1000 21-field objects>]}` (`Idempotency-Key == "batch-" + sha256("\x1f".join(ids))`).
  - **Response:** `200 {"ok": true, "accepted_count": int, "inserted_count": int, "duplicates": int}` | `401` | `422` | `503`.
- `GET /received` (⚠️ currently unauthenticated — `ISS-015`)
  - **Memory mode:** `{storage: "memory", total_requests, unique_events, duplicates, last_5_events, cached_ids, max_cached_ids, evicted_ids}`
  - **Mongo mode:** `{storage: "mongodb", total_requests, unique_events, duplicates, last_5_events}`
