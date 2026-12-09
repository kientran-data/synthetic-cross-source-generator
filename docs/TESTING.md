---
title: Testing and Quality Assurance
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Testing & Quality Assurance

Documents all existing validation mechanisms, automated test status, live E2E verification procedures, coverage gaps, and recommended testing investments.

> **Truthfulness Policy:** Historical test results are clearly distinguished from tests actually executed during this inspection. Unexecuted tests are marked `NOT RUN`.

---

## 1. Existing Verification Entry Points (`CODE-VERIFIED`)

### 1.1 Inline Notebook Assertions (`generator/notebooks/generate.ipynb`)
Embedded directly inside the generator cells (no separate test runner):
- **Cell 05 (Person Master):** Row count, unique `person_id`/`identity_document_number`/`phone_number`/`email`, `DD-MM-YYYY HH:MM:SS` format on `created_at`, 7 non-null old/new address fields, comma counts (`>=3` old, `>=2` new), 12-digit numeric CCCD prefix alignment, 10-digit phone prefix validation, `@gmail.com` suffix, occupation membership in BLS list, 54-ethnicity membership, `0.83 <= kinh_ratio <= 0.87`, Law 2023 `document_issue_place` cutoff, `expiry > issue`.
- **Cell 08 (Source Membership):** Exact equality of `B`, `T`, `V`, `BT`, `BV`, `TV`, `BTV` against `membership_targets`; unique `person_id`.
- **Cell 10 (Vehicle & Registration):** Row count equality across all 4 tables, exact 28 source columns, `DD-MM-YYYY HH:MM:SS` format, `plate_registration_date <= created_at <= source_updated_at <= as_of`, normalized plate regex `^[0-9]{2}[A-Z0-9]+$` (no separators), unique `plate_number`/`vin_token` (len 17)/`engine_token`, no `person_id`/`vehicle_id` in source, exact motorcycle/car and white/yellow plate counts, address prefix regex.
- **Cell 12 (Telecom):** Customer/subscription/SIM counts, unique IDs/MSISDN/ICCID/IMSI, occupation/address consistency with Person Master, exact 32 source columns, no `person_id` in source, `sim_activated_at` format & ≥85% daytime ratio, CCCD issue/expiry consistency.
- **Cell 14 (BHXH):** Insured person count, exact 26 source columns, no GT columns in source, 10-digit `insurance_number` prefix match, time-aware 15-char vs. 10-char BHYT card assertions around `2021-04-01`, `insurance_agency_name` & province-matched hospital check, 10-digit numeric tax token, exhaustive 5-rule employer-occupation assertions, non-overlapping `[valid_from, valid_to)` intervals per person.
- **Cell 16 (Camera AI — Vectorized):** Exact 21 source columns, `BANNED_SOURCE_COLUMNS` absence, unique IDs/image paths, normalized plates, `DD-MM-YYYY HH:MM:SS` timestamps, vectorized trip checks (`trip_sequence` starts at 1 and increments by 1, single `vehicle_id` & `road_name` per trip, monotonic `route_position_m` and `observed_at`), `source_updated_at >= observed_at`, valid `camera_id`/`vehicle_id`/`lane_number`, vectorized `is_local_vehicle` check.
- **Cell 18 (Identity Matches):** Strict pandas `merge(..., validate=...)` cardinality checks (`one_to_one`, `one_to_many`, `many_to_one`) and zero missing BHXH records.

### 1.2 Database Loader Validations (`database/loaders/*.ipynb`)
- **Vehicle Loader:** Verifies exact 28-column schema and PostgreSQL `udt_name` types, rejects non-empty table, verifies `COUNT(*) > 0`.
- **Camera Loader:** Verifies exact 21-column ordinal schema, rejects non-empty table, verifies zero rows with `observed_at IS NULL OR source_updated_at IS NULL OR source_updated_at < observed_at`.

### 1.3 Automated Unit Test Suite (`pytest`) — Local Working-Tree Status
- In Git commit `fad9168`, 17 unit tests were committed under `tests/` (`test_camera_publisher.py` [10], `test_camera_webhook_api.py` [4], `test_loader_path.py` [3]) with root `conftest.py`.
- **Current Working-Tree Status (`CODE-VERIFIED` on `2026-11-26`):** All 4 files are **deleted locally** (`git status`: `D`). Therefore `pytest tests/` **cannot currently run** in the working tree (`STATUS: NOT RUN — files deleted in working tree`).

---

## 2. How to Execute Validation Safely

### Docker & Service Config Check (Non-Destructive)
```bash
docker compose config --quiet
docker compose ps -a
```

### Live HTTP API Smoke Tests (Requires Running Docker Stack + `.env`)
```bash
# Health checks (all 4 services)
curl -sf http://localhost:8000/health
curl -sf http://localhost:8001/health
curl -sf http://localhost:8002/health
curl -sf http://localhost:8080/health

# Publisher data-source readiness
curl -sf -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" http://localhost:8001/publisher/status

# Replay safety check (expect HTTP 400 when confirm=false)
curl -s -o /dev/null -w "%{http_code}\n" -X POST \
  -H "Content-Type: application/json" -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" \
  -d '{"confirm": false}' http://localhost:8001/publisher/replay

# Vehicle & Camera Query API auth + schema check
curl -sf -H "X-API-Key: $VEHICLE_API_KEY" "http://localhost:8000/api/v1/vehicles?limit=1&cccd=000000000000"
curl -sf -H "X-API-Key: $CAMERA_QUERY_API_KEY" "http://localhost:8002/api/v1/camera/observations?camera_id=CAM_HN_PVD_01&limit=1"
```

### Generator Notebook Validation
Execute `generator/notebooks/generate.ipynb` top-to-bottom on a clean kernel (overwrites `output/*.csv` unless `SYSTEM_CONFIG["write_csv"] = False`).

---

## 3. Verification Coverage Matrix (AS-IS vs. Recommended)

| Quality Dimension | Current Coverage | Status | Recommended Next Test (`PROPOSED`) |
|---|---|---|---|
| Schema & column counts (CSV/DB/API) | Inline assertions + loader checks + Webhook `SOURCE_FIELDS` | **COVERED** | Automated schema contract test comparing CSVs, DDL, and API `SOURCE_COLS` |
| Primary key & candidate key uniqueness | Inline assertions (Cells 05–18) + DB PK + Mongo `_id` | **COVERED** | Keep in CI |
| Data formats (CCCD, phone, plates, DMY datetimes) | Inline regex assertions | **COVERED** | Add CSV reload test checking leading-zero preservation with `dtype=str` |
| 3-way Venn membership counts | Cell 08 exact assertions | **COVERED** | Add perturbation tests across edge Venn configs (0%, 100%, infeasible errors) |
| Domain business rules (5-rule BHXH, BHYT, Law 2023, trips) | Inline assertions (Cells 05, 10, 12, 14, 16) | **PARTIAL** | Add temporal cross-checks (`dob + 18 <= plate_reg_date`, `manufacture_year <= reg_year`) |
| Configuration perturbation tests | **NONE** | **GAP** | Test changing every `USER_CONFIG`/`LOGIC_CONFIG` key actually changes output (catches `ISS-001`–`ISS-005`) |
| Seed reproducibility test | **NONE** | **GAP** | Run twice with same seed and assert identical hashes (currently fails on `gt_person_master.created_at`, `ISS-006`) |
| Ground truth leakage prevention | Inline banned-column checks + Publisher `SOURCE_COLS` | **COVERED** | Extend automated check across all 4 sources and API responses |
| Microservice unit & integration tests | Present in `fad9168`, deleted in working tree | **GAP (local)** | Restore/maintain `pytest` suite covering all 4 services (including `vehicle_api` & `camera_query_api`) |
| Privacy / non-contactability checks | **NONE** | **GAP** | Verify synthetic-only markers or reserved demonstration domains if adopted |

---

## 4. Inspection Execution Record (`2026-11-26`)

During this documentation audit (respecting read-only boundaries):
- **CSV artifact inspection (`TEST-VERIFIED` via read-only Python check on `output/`):** Verified all 12 CSVs exist, column counts match code, zero unexpected nulls, 100% key uniqueness (`person_id`, `identity_document_number`, `plate_number`, `sub_id`, `msisdn`, `observation_id`, `camera_id`), and 100% cross-source referential integrity (`camera plates ⊆ src_vehicle`, all source CCCDs `⊆ gt_person_master`).
- **`generate.ipynb` execution:** `NOT RUN` (task boundary forbids modifying tracked notebooks or overwriting user datasets).
- **`pytest tests/`:** `NOT RUN` (`tests/` and `conftest.py` are deleted in the current working tree).
- **Live Docker Compose execution:** Checked via `docker compose config --quiet` during Phase 3 validation.

> Passing format and schema assertions does **not** prove legal compliance, statistical realism, zero privacy collision risk, or fuzzy-matching benchmark adequacy.
