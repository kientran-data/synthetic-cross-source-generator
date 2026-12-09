---
title: AI Session Handoff Context
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# AI Session Handoff Context

Compact bootstrap context for a newly introduced AI coding agent. For mandatory engineering rules, read [`AGENTS.md`](../AGENTS.md) first.

---

## 1. Project Identity & Mission

**Synthetic Cross-Source Identity Data Generator (Vietnam)** synthesizes interconnected Vietnamese datasets across four domains—**Social/Health Insurance (BHXH/BHYT)**, **Mobile Telecom**, **Vehicle Registrations**, and **AI Traffic Camera (ANPR) Observations**—with isolated ground truth, PostgreSQL loaders, and four Dockerized FastAPI microservices (`vehicle_api`, `camera_query_api`, `camera_publisher`, `camera_webhook_api`). Its purpose is to power Entity Resolution, Record Linkage, and streaming ingestion testing without using real citizen data.

## 2. Snapshot & Working-Tree State (`CODE-VERIFIED`)

- **Branch / Commit:** `deploy` at `fad9168` (`2026-11-09`). `main` is behind at `c0a4b07`.
- **Important working-tree delta:** The user locally deleted `conftest.py`, `scripts/switch_storage_mode.sh`, `scripts/replay_to_mongo.sh`, and `tests/test_*.py` (6 unstaged deletions against `fad9168`). **Preserve these deletions** unless the user asks to restore them.
- **Artifacts on disk (`ARTIFACT-OBSERVED`):** `output/sources/` (4 CSVs) and `output/ground_truth/` (8 CSVs) currently hold a 50,000-person / 50,000-vehicle / 50,000-observation snapshot generated on `03-11-2026` matching `USER_CONFIG`.

## 3. Current Architecture & Entry Points

Two decoupled planes bridged by CSV files in `output/sources/`:

1. **Batch Synthesis Plane (Jupyter Notebook):**
   - `generator/notebooks/generate.ipynb` (21 cells, 10 code cells executed sequentially):
     - Cell 01: Config (`USER_CONFIG`, `DERIVED_CONFIG`, `DEFAULT_CONFIG`, `LOGIC_CONFIG`, `SYSTEM_CONFIG` merged into `CONFIG`).
     - Cell 03: Loads 16 of 19 reference catalogues in `generator/data/reference/` (note intentional directory spelling: `road_localtion`).
     - Cell 05: 3-way Venn membership (`allocate_source_membership_venn`, `seed+4`) + `gt_person_master` (`seed+3`, `seed+17`, `seed+2025`).
     - Cell 08: Validates 8 disjoint Venn regions.
     - Cell 10: Vehicles, registrations, plate assignments (`seed+5`, `seed+31`).
     - Cell 12: Telecom customers, 1–3 SIM subscriptions/customer (`seed+6`).
     - Cell 14: BHXH/BHYT 1–2 periods/person, 5-rule employer-occupation matching (`seed+7`).
     - Cell 16: Camera AI trips across 20 OSM-derived cameras on 4 Hanoi/HCMC roads (`seed+11`), vectorized trip validation.
     - Cell 18: Vectorized `pandas.merge` building `gt_identity_matches.csv` (BHXH ∩ Telecom, 1 row per `(person_id, sub_id)`, first BHXH period only).
     - Cell 20: Atomic UTF-8-SIG CSV export of 12 files (`safe_to_csv`).
2. **Operational Serving & Streaming Plane (Docker Compose + Loaders):**
   - `database/loaders/load_vehicle_registration.ipynb` → `public.vehicle_registrations` (28 cols).
   - `database/loaders/load_camera_observation.ipynb` → `public.camera_observations` (21 cols + 2 indexes).
   - `services/vehicle_api/main.py` (`:8000`): `GET /health`, `GET /api/v1/vehicles` (`plate_number`, `cccd`, `created_at_from`, `created_at_to`, `limit`, `offset`; header `X-API-Key`).
   - `services/camera_query_api/main.py` (`:8002`): `GET /health`, `GET /api/v1/camera/observations` (`camera_id`, `observed_at_from`, `observed_at_to`, `limit`, `offset`; header `X-API-Key`).
   - `services/camera_publisher/main.py` (`:8001`, `--workers 1`): Reads `camera_observations` in bounded batches, streams to Webhook with `Idempotency-Key` and optional Bearer token, manages singleton checkpoint in `public.camera_publisher_state`. Endpoints: `/health`, `/publisher/status`, `/publisher/config`, `/publisher/start`, `/publisher/stop`, `/publisher/reset`, `/publisher/replay` (header `X-Admin-Key`).
   - `services/camera_webhook_api/main.py` (`:8080`): `GET /health`, `POST /api/camera/events` (single or `{"events":[...]}` up to 1,000, Bearer auth + `Idempotency-Key`), `GET /received` (unauthenticated). Supports `memory` (bounded FIFO `MEMORY_MAX_SEEN_IDS` + last 5 payloads) or `mongo` (`_id = observation_id` durable dedup in MongoDB 8, optional `mongo` Compose profile).

## 4. Implemented vs. Missing Capabilities

- **Implemented:** Full 4-source synthesis, 3-way Venn overlap, dual 2025 old/new administrative addresses, standardized alphanumeric plates (`[A-Z0-9]+`), `DD-MM-YYYY HH:MM:SS` datetimes, atomic export, Postgres loaders for Vehicle & Camera, 4 Dockerized APIs, graceful Publisher startup on empty DB, safe Replay to MongoDB, bounded RAM Webhook mode.
- **Not Implemented:** Noise/typos/OCR corruption, hard-negative match pairs, exported GT mappings for Telecom/BHXH (`gt_telecom_customers`, `gt_subscriptions`, `gt_sim_cards`, `gt_insurance_records` remain in-memory only), BHXH/Telecom DB loaders or APIs, modular `src/` Python package/CLI, root `requirements.txt`, CI/CD pipeline.

## 5. Critical Invariants & Configuration Gotchas

1. **Ground truth isolation:** Never leak `person_id`, `vehicle_id`, `registered_owner_person_id`, `trip_id`, `insurance_record_id` into `output/sources/*.csv` or APIs.
2. **String identifiers:** Always read/treat CCCD (12d), MSISDN (10d), BHXH (10d), BHYT (10/15ch), ward/province codes, and tax tokens as strings (`dtype=str`).
3. **Config-vs-code drift (DO NOT assume `LOGIC_CONFIG` keys work without checking!):**
   - `bhxh_multi_period_rate=0.15` is **ignored**; Cell 14 hardcodes `0.20` (`ISS-001`).
   - `birth_year_min/max`, `cccd_issue_start/end`, `kinh_ethnicity_prob`, `bhxh_salary_min/max_hundred_k`, `earliest_work_date`, `telecom_plan_*`, and `write_postgres` are **bypassed or unused** (`ISS-002`–`ISS-004`).
   - Cell 10 hardcodes `as_of = date(2026, 10, 26)` and keeps a dead `issue_dates` dict that still consumes `vehicle_rng` (`ISS-005`).
   - `.env` precedence: `WEBHOOK_STORAGE_MODE` overrides `COMPOSE_PROFILES` in `docker-compose.yml` (`ISS-014`).
4. **Nondeterminism bug:** `gt_person_master.created_at` uses `datetime.now()` (`ISS-006`), breaking byte-for-byte reproducibility.
5. **Security / Ops risks:** `GET /received` on Webhook lacks auth (`ISS-015`); `vehicle_registrations` lacks indexes on `owner_document_number` and `created_at` (`ISS-016`); `vehicle_api` and `camera_publisher` containers run as `root` (`ISS-017`).

## 6. Top Priorities & Open Decisions

- **Immediate P0:** Wire bypassed `LOGIC_CONFIG` parameters (`ISS-001`–`ISS-004`), fix `datetime.now()` nondeterminism (`ISS-006`), export missing GT tables (`ISS-008`), add root dependency manifest (`ISS-018`).
- **Open Decisions (require project-owner approval):**
  1. Should `tests/` and `scripts/` remain deleted or be restored/reorganized?
  2. Should `gt_identity_matches.csv` stay BHXH ∩ Telecom (first BHXH row) or expand to all BHXH periods and Vehicle/Camera links?
  3. Should CCCD 3-digit prefix remain coupled to `residence_province` or decouple into separate `birth_province` vs. `residence_province`?
  4. Should `GET /received` on Webhook require Bearer auth?
  5. When to extract `generate.ipynb` into an importable `src/` Python package + CLI?

## 7. Resuming Work Safely

1. Check `git status --short` and `docker compose ps`.
2. Consult [`docs/KNOWN_ISSUES.md`](KNOWN_ISSUES.md) and [`docs/ROADMAP.md`](ROADMAP.md) to pick a scoped task.
3. Read only the relevant Layer 3 doc via [`docs/INDEX.md`](INDEX.md).
4. Make minimal edits, validate honestly (never claim unexecuted tests pass), and update docs per [`AGENTS.md`](../AGENTS.md).
