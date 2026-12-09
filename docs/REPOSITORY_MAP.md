---
title: Repository Map
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Repository Map

Authoritative navigation map of `synthetic-cross-source-generator` (`CODE-VERIFIED` against working tree and commit `fad9168`). Use this to locate files, notebook cells, functions, and change-risk boundaries without rescanning the repository.

---

## 1. Top-Level Directory Inventory

| Path | Type | Maintained / Generated | Purpose | Change Risk |
|---|---|---|---|---|
| `AGENTS.md`, `README.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, `CHANGELOG.md` | Docs | Manually maintained | Top-level onboarding, architecture, agent rules | Low |
| `docs/` | Docs | Manually maintained | Structured Layer 1–4 knowledge base & ADRs | Low |
| `docker-compose.yml` | Infra | Manually maintained | Defines 6 containers (`postgres`, `mongodb` [profile], 4 FastAPI APIs) + 2 volumes | **High** — impacts ports, env precedence, profiles |
| `.env.example` | Config | Manually maintained | Safe template for `.env` (no real secrets) | Medium |
| `.env` | Config | Local only (gitignored) | Active runtime secrets & storage mode | **Critical** — never commit or print values |
| `.gitignore` | Config | Manually maintained | Excludes `.env`, `output/`, caches, large OSM files | Low |
| `generator/notebooks/generate.ipynb` | Notebook | Manually maintained | Monolithic 21-cell synthetic data generator | **High** — shared cell globals & RNG stream coupling |
| `generator/data/reference/` | Data | Manually maintained / preprocessed | 19 reference catalogues (~51.1 MB total; `street_candidates_by_ward.json` is 41.7 MB) | **High** — changing items alters RNG picks & validation |
| `database/loaders/` | Notebooks | Manually maintained | 2 PostgreSQL `COPY` loader notebooks | Medium — schema must match CSVs and APIs |
| `services/vehicle_api/` | Service | Manually maintained | Port `8000` Vehicle Registration Lookup API | High — public query contract |
| `services/camera_publisher/` | Service | Manually maintained | Port `8001` Stateful Camera Publisher (`--workers 1`) | **High** — checkpointing, replay, SSRF guard |
| `services/camera_query_api/` | Service | Manually maintained | Port `8002` Camera Observation Query API | High — public query contract |
| `services/camera_webhook_api/` | Service | Manually maintained | Port `8080` Camera Webhook receiver (RAM / MongoDB) | **High** — idempotency, dedup, storage modes |
| `output/sources/` | Artifacts | Generated (gitignored) | 4 operational source CSVs (~110 MB at 50K scale) | Generated — never hand-edit |
| `output/ground_truth/` | Artifacts | Generated (gitignored) | 8 ground-truth CSVs (~79 MB at 50K scale) | Generated — never hand-edit |

### Working Tree vs. `HEAD` (`fad9168`) Discrepancy (`CODE-VERIFIED`)
The following 6 files exist in Git commit `fad9168` but are **deleted in the local working tree** (`git status`: `D`):
- `conftest.py`
- `scripts/switch_storage_mode.sh`
- `scripts/replay_to_mongo.sh`
- `tests/test_camera_publisher.py`
- `tests/test_camera_webhook_api.py`
- `tests/test_loader_path.py`

### Notable Historical Paths (No Longer Present)
- `data/reference/` → Moved to `generator/data/reference/` in `e7be6ee`.
- `requirements.txt` (root), `generator/notebooks/test_srouce.ipynb`, `generator/notebooks/check_data.ipynb`, `generator/notebooks/read_open_street_map.ipynb`, `generator/scripts/*.py` → Removed in `e7be6ee`.
- **Intentional typo preserved in path:** `generator/data/reference/road_localtion/processed/camera_road_catalog.json` (`road_localtion`, not `road_location`). Do not rename without updating Cell 16 of `generate.ipynb`.

---

## 2. Notebook Cell Inventory

### 2.1 `generator/notebooks/generate.ipynb` (21 Cells — 10 Code Cells)

| Cell | Title / Header | Lines | Key Functions / Variables | Inputs | Outputs |
|---:|---|---:|---|---|---|
| **01** | Config | 206 | `USER_CONFIG`, `DERIVED_CONFIG`, `DEFAULT_CONFIG`, `LOGIC_CONFIG`, `SYSTEM_CONFIG`, `CONFIG`, `rng` | `hobbies.json` | `PROJECT_ROOT`, `ROOT`, `OUTPUT_DIR`, `CONFIG` |
| **03** | Load Reference Data | 244 | `load_json()`, `load_names()`, `norm_text_cw()`, `strip_admin_prefix_cw()`, `normalize_prov_name()` | 13 files in `generator/data/reference/` | `boy_names`, `girl_names`, `ethnicities`, `province_codes`, `provinces`, `wards` (+`crosswalk`), `street_by_ward`, `telco_operators`, `prefix_to_operator`, `jobs_reference`, `employer_rules`, `hospitals_by_province` |
| **05** | Generate Person Master | 584 | `norm_prov_name()`, `remove_diacritics()`, `to_e164_format()`, `calculate_cccd_expiry()`, `allocate_source_membership_venn()` | `CONFIG`, Cell 03 lookups | `gt_person_master` (40 cols), `gt_source_membership` (4 cols), `bhxh_ids`, `telecom_ids`, `owner_ids`, `venn_counts` |
| **08** | Generate Source Membership | 52 | Inline Venn assertions | `gt_source_membership`, `membership_targets` | Verified summary printout |
| **10** | Vehicle & Registration | 513 | `normalize_province()` | `vehicles.json`, `vietnam_license_plates.json`, `province.json`, `ward.json`, `gt_person_master`, `gt_source_membership` | `gt_vehicles` (8 cols), `gt_vehicle_registrations` (6 cols), `gt_plate_assignments` (9 cols), `src_vehicle_registration` (28 cols) |
| **12** | Generate Telecom Data | 298 | Inline customer/SIM loop | `CONFIG`, `gt_source_membership`, `gt_person_master`, `operator_*` | `gt_telecom_customers`*, `gt_subscriptions`*, `gt_sim_cards`*, `src_telecom` (32 cols) |
| **14** | Generate BHXH | 537 | `pick_employer()`, `random_date()`, `optional_end()` | `CONFIG`, `gt_source_membership`, `gt_person_master`, `hospitals_by_province`, `employer_rules` | `gt_insurance_records`*, `src_bhxh` (26 cols) |
| **16** | Camera AI & Observations | 570 | `province_key()`, `parse_time()`, `parse_valid_time()`, `valid_for_trip()` | `camera_road_catalog.json`, `gt_vehicles`, `gt_plate_assignments`, `gt_vehicle_registrations` | `gt_cameras` (24 cols), `gt_camera_observations` (26 cols), `src_camera_observation` (21 cols) |
| **18** | Build GT Identity Matches | 143 | Vectorized `pandas.merge` chain | `gt_source_membership`, `gt_telecom_customers`, `src_telecom`, `gt_person_master`, `src_bhxh` | `df_matches` (14 cols) |
| **20** | Export Data to CSV | 101 | `safe_to_csv()` | 4 source DataFrames + 8 GT DataFrames | 12 UTF-8-SIG CSVs in `output/` |

*\*Not exported in Cell 20.*

### 2.2 Database Loader Notebooks

| Notebook | Cell | Responsibility |
|---|---:|---|
| `database/loaders/load_vehicle_registration.ipynb` | 0 | Locates `docker-compose.yml`, validates 28-col CSV, creates/verifies `public.vehicle_registrations` (`plate_number PK`) |
| `database/loaders/load_vehicle_registration.ipynb` | 2 | Sets `DateStyle='ISO, DMY'` & `Asia/Ho_Chi_Minh`, rejects non-empty table, streams 4 MB chunks via `COPY FROM STDIN`, prints min/max timestamps |
| `database/loaders/load_camera_observation.ipynb` | 1 | Locates `docker-compose.yml` + `output/sources`, validates 21-col CSV, creates `public.camera_observations` (`observation_id PK`) + 2 B-tree indexes |
| `database/loaders/load_camera_observation.ipynb` | 2 | Sets `DateStyle='ISO, DMY'` & `Asia/Ho_Chi_Minh`, rejects non-empty table, `COPY FROM STDIN`, asserts no NULL timestamps or `source_updated_at < observed_at` |

---

## 3. Microservices Function & Endpoint Inventory (`CODE-VERIFIED`)

| Service File | Port | Key Functions / Models | Endpoints | Dependencies |
|---|---:|---|---|---|
| `services/vehicle_api/main.py` | 8000 | `verify_api_key`, `get_connection`, `normalize_plate`, `format_datetime_vn`, `parse_date_filter` | `GET /health`, `GET /api/v1/vehicles` | `fastapi`, `uvicorn[standard]`, `psycopg[binary]`, `python-dotenv` (in `Dockerfile`; no `requirements.txt`) |
| `services/camera_publisher/main.py` | 8001 | `normalize_plate`, `db`, `check_data_source_readiness`, `initialize`, `get_state`, `get_rows`, `make_batches`, `build_payload`, `update_progress`, `set_error`, `set_completed`, `verify_target`, `authenticate`, `post_batch`, `worker_loop`, `lifespan`; models `PublisherConfig`, `ReplayConfig` | `GET /health`, `GET /publisher/status`, `POST /publisher/config`, `POST /publisher/start`, `POST /publisher/replay`, `POST /publisher/stop`, `POST /publisher/reset` | `fastapi`, `uvicorn[standard]`, `psycopg[binary]`, `httpx` |
| `services/camera_query_api/main.py` | 8002 | `verify_api_key`, `get_connection`, `parse_time_filter`, `format_datetime_vn` | `GET /health`, `GET /api/v1/camera/observations` | `fastapi`, `uvicorn`, `psycopg[binary]`, `python-dotenv` |
| `services/camera_webhook_api/main.py` | 8080 | `build_mongo_uri`, `parse_timestamp`, `validate_and_normalize`, `parse_memory_max_seen_ids`, `lifespan`, `check_auth` | `GET /health`, `POST /api/camera/events`, `GET /received` | `fastapi`, `uvicorn`, `pymongo` |

---

## 4. Task-to-Location Quick Lookup

| If You Need To... | Go Directly To |
|---|---|
| Change population, coverage, overlap, or observation count | `generator/notebooks/generate.ipynb` Cell 01 (`USER_CONFIG`) |
| Fix bypassed `LOGIC_CONFIG` parameters | `generate.ipynb` Cells 05, 10, 12, 14 |
| Change CCCD, name, address, phone, or email generation | `generate.ipynb` Cell 05 |
| Change license plate format or vehicle attributes | `generate.ipynb` Cell 10 |
| Change SIM counts, IMSI/ICCID, or telecom plans | `generate.ipynb` Cell 12 |
| Change BHXH/BHYT card rules or employer-occupation matching | `generate.ipynb` Cell 14 (`pick_employer`) |
| Change road corridors, camera trips, or ANPR validation | `generate.ipynb` Cell 16 + `generator/data/reference/road_localtion/processed/camera_road_catalog.json` |
| Change BHXH ∩ Telecom match manifest logic | `generate.ipynb` Cell 18 |
| Change exported filenames or add exported GT CSVs | `generate.ipynb` Cell 01 (`output_filenames`) & Cell 20 (`export_queue`) |
| Modify PostgreSQL DDL or CSV `COPY` loading | `database/loaders/load_vehicle_registration.ipynb` / `load_camera_observation.ipynb` |
| Change Vehicle query filters or response format | `services/vehicle_api/main.py` |
| Change Camera streaming batching, retries, readiness, or replay | `services/camera_publisher/main.py` |
| Change Camera query filters | `services/camera_query_api/main.py` |
| Change Webhook validation, FIFO RAM cap, or MongoDB dedup | `services/camera_webhook_api/main.py` |
| Change container ports, profiles, or env mappings | `docker-compose.yml` + `.env.example` |
