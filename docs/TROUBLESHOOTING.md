---
title: Troubleshooting Guide
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Troubleshooting Guide

Diagnostic playbooks covering **observed issues** (marked `OBSERVED`) and **foreseeable operational failures** (marked `ANTICIPATED`) across notebook generation, loaders, and Docker microservices.

---

## 1. Generator Notebook Issues (`generate.ipynb`)

### T-01: `ValueError: Cấu hình bất khả thi: Vùng Venn '...' bị âm` (`ANTICIPATED`)
- **Cause:** Incompatible coverage/overlap rates in `USER_CONFIG` (remember: `bhxh_telecom_overlap_rate` uses `total_persons` as denominator, whereas `*_vehicle_overlap_rate` uses `V = round(total_persons * vehicle_owner_rate)`), or `total_vehicles < round(total_persons * vehicle_owner_rate)`.
- **Resolution:** Check the 8 non-negativity inequalities in [`CONFIGURATION.md`](CONFIGURATION.md#2-mathematical-feasibility-constraints-3-way-venn-membership) and adjust `USER_CONFIG` in Cell 01.

### T-02: Changing a `LOGIC_CONFIG` Parameter Has No Effect (`OBSERVED` — `ISS-001`–`ISS-005`)
- **Symptoms:** Changing `bhxh_multi_period_rate`, `birth_year_min/max`, `cccd_issue_start/end`, `bhxh_salary_*`, `earliest_work_date`, `kinh_ethnicity_prob`, or `telecom_plan_*` does not alter generated CSVs.
- **Cause:** Those parameters are currently bypassed by hardcoded literals in Cells 05, 10, 12, and 14.
- **Diagnostic:** Consult the **Status** column in [`CONFIGURATION.md`](CONFIGURATION.md#13-logic_config-️-multiple-parameters-currently-bypassed).

### T-03: `FileNotFoundError` for `hobbies.json`, `street_candidates_by_ward.json`, or `camera_road_catalog.json` (`ANTICIPATED`)
- **Cause:** Notebook launched outside the repository tree, or `generator/data/reference/` is incomplete/renamed (note the intentional path `road_localtion/processed/camera_road_catalog.json`).
- **Resolution:** Verify working directory is inside the repo containing `.git` or `docker-compose.yml`, and verify all 19 reference files exist (`REFERENCE_DATA.md`).

### T-04: `[CẢNH BÁO]: File ... đang bị khóa` & `*_new.csv` Exported (`ANTICIPATED` — Windows)
- **Cause:** An existing `output/**/*.csv` is open in Microsoft Excel or another process locking the file during `os.replace()`.
- **Resolution:** Close Excel/viewers, delete the `*_new.csv` fallback if unneeded, and re-run Cell 20.

### T-05: Lost Leading Zeros When Opening CSVs in Excel or Pandas (`ANTICIPATED`)
- **Symptoms:** CCCD becomes 11 digits (`72173355187`), phone drops leading `0`, or BHXH/tax tokens turn into scientific notation.
- **Cause:** Default type inference treats numeric-looking strings as `int64`/`float64`.
- **Resolution:** Always read CSVs in Python with `pd.read_csv(..., dtype=str, keep_default_na=False)` (or explicit `dtype` dict for identifier columns).

### T-06: Two Runs With `seed=42` Have Different `gt_person_master.csv` Hashes (`OBSERVED` — `ISS-006`)
- **Cause:** `gt_person_master.created_at` calls `datetime.now()` in Cell 05 L503.
- **Diagnostic:** Compare all columns except `created_at`—they should match identically if run top-to-bottom on a clean kernel.

---

## 2. Database Loader Issues (`database/loaders/*.ipynb`)

### T-07: `RuntimeError: Bảng ... đã có dữ liệu. Không tự động import trùng` (`OBSERVED`)
- **Cause:** Safety guard preventing duplicate imports or silent truncation when `vehicle_registrations` or `camera_observations` already has rows.
- **Safe Resolution (Local Dev Only):** Only if you explicitly want to replace local data:
  ```bash
  docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "TRUNCATE TABLE public.camera_observations;"
  ```
  Then re-run Cell 2 of the loader and call `POST /publisher/reset`.

### T-08: `ValueError: Schema không khớp CSV` (`ANTICIPATED`)
- **Cause:** CSV columns were modified in `generate.ipynb` without migrating PostgreSQL DDL, or an outdated CSV is in `output/sources/`.
- **Diagnostic:** Compare `head -n 1 output/sources/src_camera_observation.csv` against `DATA_CONTRACTS.md` (must be exact 21 columns in exact order for Camera, 28 for Vehicle).

---

## 3. Docker Compose & Microservice Issues

### T-09: Switched `COMPOSE_PROFILES=mongo` in `.env`, Yet Webhook `/health` Still Reports `"storage":"memory"` (`OBSERVED` — `ISS-014`)
- **Cause:** `docker-compose.yml` evaluates `WEBHOOK_STORAGE_MODE: ${WEBHOOK_STORAGE_MODE:-${COMPOSE_PROFILES:-memory}}`. If `.env` still has `WEBHOOK_STORAGE_MODE=memory` (copied from `.env.example`), it overrides `COMPOSE_PROFILES=mongo`.
- **Resolution:** Set **both** `COMPOSE_PROFILES=mongo` and `WEBHOOK_STORAGE_MODE=mongo` in `.env`, then run `docker compose up -d --force-recreate camera-webhook-api`.

### T-10: Webhook Fails Startup With `RuntimeError: MongoDB did not become ready` After Stopping MongoDB (`OBSERVED`)
- **Cause:** `mongodb` container was stopped, but `.env` still had `COMPOSE_PROFILES=mongo` or `WEBHOOK_STORAGE_MODE=mongo` when recreating `camera-webhook-api`.
- **Resolution:** Set `COMPOSE_PROFILES=` and `WEBHOOK_STORAGE_MODE=memory` in `.env`, stop `mongodb` (`docker compose --profile mongo stop mongodb`), then run `docker compose up -d --force-recreate camera-webhook-api`.

### T-11: `POST /publisher/start` Returns `503 Service Unavailable` (`OBSERVED` — Expected Guard)
- **Cause:** `public.camera_observations` has not been imported yet, is missing columns, or has `NULL` `source_updated_at`.
- **Diagnostic:** Call `GET /publisher/status` (with `X-Admin-Key`) and read `data_source.message`.
- **Resolution:** Run `database/loaders/load_camera_observation.ipynb`, then call `POST /publisher/start` again (no container rebuild needed).

### T-12: `POST /publisher/replay` Returns `400` or `409` (`OBSERVED` — Expected Guard)
- **`400`:** Request body missing `"confirm": true`.
- **`409` (running):** Call `POST /publisher/stop` first.
- **`409` (not mongodb):** Webhook `/health` reported `storage: "memory"`. Switch Webhook to Mongo mode first and verify `GET http://localhost:8080/health` returns `{"status":"ok","storage":"mongodb"}`.

### T-13: Webhook Rejects Events With `401` or `422` (`OBSERVED`)
- **`401`:** `PUBLISHER_TARGET_BEARER_TOKEN` does not match `CAMERA_WEBHOOK_BEARER_TOKEN` in `.env`, or `Authorization: Bearer ...` header is missing.
- **`422`:** Payload keys do not match exact 21 `SOURCE_FIELDS`, `observed_at`/`source_updated_at` format is invalid, or `Idempotency-Key` does not equal `observation_id` (single) / `batch-<sha256("\x1f".join(ids))>` (batch).

### T-14: `vehicle-api` or `camera-query-api` Returns `400` / `422` Using `README` Old Params (`OBSERVED` — Fixed in Docs)
- **Cause:** Old `README.md` listed `owner_document_number`, `created_from`, `page`, `page_size`.
- **Resolution:** Use actual verified query parameters (`DATA_CONTRACTS.md`):
  - Vehicle API: `plate_number`, `cccd`, `created_at_from`, `created_at_to`, `limit`, `offset`.
  - Camera Query API: `camera_id` (required), `observed_at_from`, `observed_at_to`, `limit`, `offset`.

### T-15: `ModuleNotFoundError: No module named 'services'` When Running `pytest` (`OBSERVED`)
- **Cause:** `conftest.py` (which adds repo root to `sys.path`) is absent from working tree, or `PYTHONPATH=.` was not set.
- **Resolution:** Run `PYTHONPATH=. pytest` if tests are present, or keep root `conftest.py`.
