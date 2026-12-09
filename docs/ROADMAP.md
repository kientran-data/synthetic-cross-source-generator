---
title: Development Roadmap
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Development Roadmap

Incremental, evidence-grounded engineering roadmap derived from [`PROJECT_STATUS.md`](PROJECT_STATUS.md) and [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md). All milestones below are **`PROPOSED` recommendations** unless explicitly approved by the project owner; no dates or owners are fabricated.

---

## Priority Overview

- **P0 — Correctness, Config Integrity & Reproducibility:** Fix silent config bypasses, determinism bug, missing GT exports, and packaging gaps.
- **P1 — Operational Hardening & Complete Source Coverage:** Harden APIs/DB indexes, close security gaps, and optionally extend DB/API coverage to BHXH and Telecom.
- **P2 — Benchmark Realism & Noise Engine:** Add deterministic noise, missingness, OCR errors, hard negatives, and multi-source evaluation contracts.
- **P3 — Engineering Maturity & Modularization:** Extract `src/` Python package + CLI, add automated CI, versioned manifests, and scalability improvements.

---

## P0 — Correctness & Foundational Integrity (`PROPOSED`)

### Milestone P0.1: Configuration Wiring & Deterministic Baseline
- **Objective:** Ensure every declared `CONFIG` parameter controls actual runtime behavior and achieves true byte-for-byte seed reproducibility.
- **Prerequisites:** Current `deploy` branch (`fad9168`).
- **Affected Components:** `generator/notebooks/generate.ipynb` (Cells 01, 05, 10, 12, 14, 20), `.env.example`.
- **Proposed Deliverables:**
  - Wire `bhxh_multi_period_rate` (`ISS-001`), `birth_year_min/max`, `cccd_issue_start/end`, `kinh_ethnicity_prob` (`ISS-002`), `bhxh_salary_*`, `earliest_work_date` (`ISS-003`), `telecom_plan_*` (`ISS-004`), and `as_of_date` in Cell 10 (`ISS-005`).
  - Replace `datetime.now()` in `gt_person_master.created_at` with deterministic `CONFIG`-based timestamp (`ISS-006`).
  - Resolve `.env.example` `WEBHOOK_STORAGE_MODE` precedence pitfall (`ISS-014`).
- **Risks:** Fixing `bhxh_multi_period_rate` and removing dead `issue_dates` in Cell 10 will change generated rows for `seed=42` (intentional seed-version break).
- **Acceptance Criteria:** Two consecutive runs with `seed=42` produce identical SHA-256 hashes for all 12 CSVs; perturbation tests prove every active `CONFIG` key modifies output as documented.

### Milestone P0.2: Complete Ground Truth Exports & Dependency Manifests
- **Objective:** Guarantee lossless record-to-entity evaluation mappings before noise is added, and formalize Python dependencies.
- **Prerequisites:** Owner decision on `OD-04` and `OD-01`.
- **Affected Components:** `generate.ipynb` Cell 01 & 20, root `requirements.txt` (or `pyproject.toml`), `services/vehicle_api/requirements.txt`.
- **Proposed Deliverables:**
  - Export `gt_telecom_customers.csv`, `gt_subscriptions.csv`, `gt_sim_cards.csv`, and `gt_insurance_records.csv` (`ISS-008`).
  - Add root notebook dependency manifest and pinned `services/vehicle_api/requirements.txt` (`ISS-018`).
  - Vectorize Cell 14 `src_bhxh.iterrows()` validation loops (`ISS-013`).
- **Acceptance Criteria:** Clean fresh-venv install runs `generate.ipynb` and loaders without manual package guessing; 1M-row Cell 14 validation completes in seconds.

---

## P1 — Operational Hardening & Domain Completeness (`PROPOSED`)

### Milestone P1.1: Database Indexing, API Security & Container Hardening
- **Objective:** Eliminate query bottlenecks and low/medium security findings in the Docker stack.
- **Affected Components:** `database/loaders/load_vehicle_registration.ipynb`, `services/camera_webhook_api/main.py`, `services/vehicle_api/Dockerfile`, `services/camera_publisher/Dockerfile`.
- **Proposed Deliverables:**
  - Add B-tree indexes on `vehicle_registrations(owner_document_number)` and `(created_at DESC, plate_number ASC)` (`ISS-016`).
  - Align on `OD-07` for `GET /received` authentication (`ISS-015`).
  - Run `vehicle-api` and `camera-publisher` containers as non-root `appuser` (`ISS-017`).
- **Compatibility:** Adding `GET /received` auth requires updating any unauthenticated monitoring/Postman calls.

### Milestone P1.2: Domain Realism Refinements (Optional, Owner-Gated)
- **Prerequisites:** Owner decisions `OD-03`, `OD-05`, `OD-08`.
- **Proposed Deliverables:**
  - Decouple `birth_province` (CCCD prefix) from `residence_province` via configurable `internal_migration_rate` (`ISS-007`).
  - Operator-specific IMSI MCC/MNC and ICCID prefixes (`ISS-010`).
  - Optional PostgreSQL loaders/APIs for BHXH and Telecom (`OD-08`).
  - Optional historical ownership transfers (`valid_to` non-null) and weighted local Hanoi/HCMC camera traffic.

---

## P2 — Data Realism & Benchmark Difficulty (`PROPOSED`)

### Milestone P2.1: Deterministic Noise, Missingness & OCR Error Engine
- **Objective:** Transform the datasets from clean exact-match baselines into realistic Entity Resolution / Record Linkage benchmarks (`ISS-011`).
- **Prerequisites:** Milestone P0.2 (exported full GT record-to-entity mappings `ISS-008` so ground truth survives noisy keys!).
- **Proposed Deliverables:**
  - Separate post-projection corruption stage driven by dedicated RNG stream (`seed + 100`) preserving clean canonical GT untouched.
  - Configurable noise profiles per source: Vietnamese diacritic stripping, character typos, name token swaps, old-vs-new address format drift, partial DOBs, missing non-PK fields, and ANPR OCR plate confusions (`0↔O`, `8↔B`, `5↔S`, `1↔I`, truncated plates).
  - Hard-negative generation (shared household address, same surname + DOB, recycled phone numbers).
  - Unified multi-source evaluation ground-truth schema (`person_id` clusters + explicit candidate-universe spec).
- **Acceptance Criteria:** Noise rates configurable to `0.0` (recovers clean baseline); zero leakage of clean canonical keys into noisy source records.

---

## P3 — Engineering Maturity (`PROPOSED`)

### Milestone P3.1: Modular Package (`src/`), CLI & Versioned Manifests
- **Objective:** Decouple generation logic from Jupyter notebook globals (`ISS-012`).
- **Proposed Deliverables:**
  - Modular Python package (`src/config`, `src/reference`, `src/entities`, `src/sources`, `src/noise`, `src/ground_truth`, `src/export`) + optional CLI (`python -m src.cli generate --config ...`) with `generate.ipynb` calling the package.
  - Machine-readable `output/run_manifest.json` (git SHA, config hash, seed, reference file checksums, output checksums).
  - Optional Parquet export alongside CSV.

### Milestone P3.2: Automated Testing & CI Pipeline
- **Objective:** Prevent config drift, schema regressions, and security mistakes automatically.
- **Prerequisites:** Owner decision `OD-01` on test suite placement.
- **Proposed Deliverables:**
  - Comprehensive `pytest` suite covering all 4 FastAPI services, loader path resolution, generator small-scale smoke run, config perturbation tests, and two-run determinism verification.
  - GitHub Actions workflow running `docker compose config --quiet`, linting, and `pytest` on every push/PR.
