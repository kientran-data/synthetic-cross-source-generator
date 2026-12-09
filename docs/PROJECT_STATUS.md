---
title: Project Status Inventory
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Project Status Inventory

Evidence-based inventory of current capabilities as of **`2026-11-26`** (branch `deploy`, commit `fad9168`).

- **Git snapshot:** `deploy` at `fad9168`; `main` behind at `c0a4b07`.
- **Working-tree snapshot:** Unstaged user deletions of `conftest.py`, `scripts/switch_storage_mode.sh`, `scripts/replay_to_mongo.sh`, and `tests/test_*.py` (6 files).
- **CSV artifact snapshot (`output/`):** 50,000-person / 50,000-vehicle / 50,000-observation run dated `03-11-2026` (`ARTIFACT-OBSERVED`), matching `USER_CONFIG` defaults.

---

## Feature & Subsystem Status Matrix

| Feature / Subsystem | Status | Implementation Evidence | Relevant Files | Test Status | Known Limitations / Issues | Next Action |
|---|---|---|---|---|---|---|
| **Canonical Person Master** | **IMPLEMENTED** | `CODE-VERIFIED`, `ARTIFACT-OBSERVED` (50,000 rows, 40 cols) | `generate.ipynb` Cell 05 | Inline assertions (`NOT RUN` in this audit); CSV keys verified | `created_at` uses `datetime.now()` (`ISS-006`); `birth_year_*`, `cccd_issue_*`, `kinh_ethnicity_prob` bypassed (`ISS-002`); CCCD prefix tied to residence (`ISS-007`) | Wire config params; fix `created_at` determinism |
| **3-Way Venn Source Membership** | **IMPLEMENTED** | `CODE-VERIFIED`, `ARTIFACT-OBSERVED` (exact 8-region partition) | `generate.ipynb` Cell 05 & 08 | Inline assertions; CSV membership verified | Denominator asymmetry (`BT` over `N`; `BV`/`TV`/`BTV` over `V`) | Preserve and add perturbation tests |
| **Dual 2025 Old/New Admin Addresses & OSM Streets** | **IMPLEMENTED** | `CODE-VERIFIED`, `ARTIFACT-OBSERVED` (3,154/3,321 OSM wards + 167 fallback) | `generate.ipynb` Cell 03 & 05; `reference/place_of_origin/*`, `reference/addresses/*` | Inline assertions | Crosswalk lacks legal effective dates; preprocessing scripts deleted in `e7be6ee` | Document provenance; keep crosswalk stable |
| **Vehicle & Registration Generator** | **IMPLEMENTED** | `CODE-VERIFIED`, `ARTIFACT-OBSERVED` (50,000 rows, 28 src cols, 3 GT tables) | `generate.ipynb` Cell 10 | Inline assertions; CSV verified | Dead `issue_dates` loop consumes `vehicle_rng`; `as_of` hardcoded (`ISS-005`); `valid_to` always null | Wire `CONFIG["as_of_date"]`; decide on ownership transfer history |
| **Telecom Generator** | **IMPLEMENTED** | `CODE-VERIFIED`, `ARTIFACT-OBSERVED` (25,000 cust / 32,432 SIMs, 32 cols) | `generate.ipynb` Cell 12 | Inline assertions; CSV verified | `gt_telecom_customers`/`gt_subscriptions`/`gt_sim_cards` not exported (`ISS-008`); fixed `898401`/`45204` ICCID/IMSI (`ISS-010`); `telecom_plan_*` bypassed (`ISS-004`) | Export GT tables; wire plan config & per-operator MNC |
| **BHXH / BHYT Generator** | **IMPLEMENTED** | `CODE-VERIFIED`, `ARTIFACT-OBSERVED` (35,000 persons / 42,099 rows, 26 cols) | `generate.ipynb` Cell 14 | Inline assertions; CSV verified | Hardcoded `0.20` multi-period rate vs. declared `0.15` (`ISS-001`); salary & `earliest_work_date` bypassed (`ISS-003`); `gt_insurance_records` not exported (`ISS-008`); O(N) `iterrows()` validation (`ISS-013`) | Fix `bhxh_multi_period_rate` wiring & vectorize checks |
| **Camera AI & ANPR Generator** | **IMPLEMENTED** | `CODE-VERIFIED`, `ARTIFACT-OBSERVED` (20 cams, 50,000 obs, 21 src / 26 GT cols) | `generate.ipynb` Cell 16; `reference/road_localtion/processed/camera_road_catalog.json` | Vectorized inline assertions; CSV verified | Clean exact plates only (no OCR noise); uniform nationwide vehicle sampling; road one-way rules unverified | Add optional OCR noise & local-traffic weighting (P2) |
| **Identity Matches Manifest (`BHXH ∩ Telecom`)** | **PARTIALLY IMPLEMENTED** | `CODE-VERIFIED`, `ARTIFACT-OBSERVED` (15,000 persons / 19,418 rows, 14 cols) | `generate.ipynb` Cell 18 | Vectorized merge cardinality validation | Only `BHXH ∩ Telecom` first BHXH period; positive exact matches only (`ISS-009`) | Decide scope (`OD-03`) for multi-period & multi-source links |
| **Atomic CSV Export** | **IMPLEMENTED** | `CODE-VERIFIED` (12 CSVs via temp file + `os.replace`) | `generate.ipynb` Cell 20 | Output files verified | 3 vehicle GT filenames hardcoded instead of `SYSTEM_CONFIG["output_filenames"]` | Wire all filenames + add `run_manifest.json` |
| **PostgreSQL Loaders (Vehicle & Camera)** | **IMPLEMENTED** | `CODE-VERIFIED` (`COPY FROM STDIN`, dynamic root detection) | `database/loaders/*.ipynb` | Non-empty guard & schema checks | Vehicle table lacks indexes on `owner_document_number`/`created_at` (`ISS-016`); no BHXH/Telecom loaders | Add secondary indexes on `vehicle_registrations` |
| **Vehicle Lookup API (`:8000`)** | **IMPLEMENTED** | `CODE-VERIFIED` (`GET /health`, `/api/v1/vehicles`) | `services/vehicle_api/` | Smoke tested previously; no local unit tests | No `requirements.txt` (unpinned in Dockerfile); runs as `root` (`ISS-017`, `ISS-018`) | Add pinned `requirements.txt` & non-root `appuser` |
| **Camera Query API (`:8002`)** | **IMPLEMENTED** | `CODE-VERIFIED` (`GET /health`, `/api/v1/camera/observations`) | `services/camera_query_api/` | Smoke tested previously; no local unit tests | None critical | Add unit tests |
| **Camera Publisher (`:8001`)** | **IMPLEMENTED** | `CODE-VERIFIED` (graceful startup, readiness check, batching, retries, `/publisher/replay`) | `services/camera_publisher/` | 10 unit tests in `fad9168` (deleted locally) | Runs as `root`; single-worker by design; no connection pooling | Add non-root `appuser` |
| **Camera Webhook API (`:8080`)** | **IMPLEMENTED** | `CODE-VERIFIED` (single & batch, `memory` FIFO / `mongo` `_id` dedup) | `services/camera_webhook_api/` | 4 unit tests in `fad9168` (deleted locally) | `GET /received` unauthenticated (`ISS-015`) | Decide auth policy for `/received` (`OD-07`) |
| **Storage Switch & Replay Shell Scripts** | **PARTIALLY IMPLEMENTED** | Committed in `fad9168`, **deleted in local working tree** | `scripts/switch_storage_mode.sh`, `scripts/replay_to_mongo.sh` (in `fad9168`) | Verified prior to local deletion | Missing from working tree (`OD-01`) | Confirm with owner whether to keep deleted or restore |
| **Automated Unit Test Suite (`pytest`)** | **PARTIALLY IMPLEMENTED** | Committed in `fad9168`, **deleted in local working tree** | `conftest.py`, `tests/test_*.py` (in `fad9168`) | `NOT RUN` (files absent locally) | Missing from working tree (`OD-01`); zero generator tests | Confirm with owner; add generator & perturbation tests |
| **Noise, Missingness & Hard-Negative Engine** | **NOT IMPLEMENTED** | `CODE-VERIFIED` (zero mutation logic in `generate.ipynb`) | — | N/A | Datasets are exact-match baselines only (`ISS-011`) | Design & build in P2 |
| **Modular Python Package (`src/`) & CLI** | **NOT IMPLEMENTED** | `CODE-VERIFIED` (no `src/`, no CLI, no `pyproject.toml`) | — | N/A | Monolithic notebook coupling (`ISS-012`) | Refactor in P3 |
| **CI/CD Automation** | **NOT IMPLEMENTED** | `CODE-VERIFIED` (no `.github/workflows/`) | — | N/A | All checks manual | Add GitHub Actions in P3 |
| **Legacy Generator Scripts & `test_srouce.ipynb`** | **DEPRECATED / REMOVED** | Removed in commit `e7be6ee` | — | N/A | OSM preprocessing scripts no longer in repo | Documented in `CHANGELOG.md` |
