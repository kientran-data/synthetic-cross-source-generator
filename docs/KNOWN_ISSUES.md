---
title: Known Issues and Technical Debt Register
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Known Issues & Technical Debt

Actionable register of verified bugs, configuration discrepancies, data-contract gaps, security findings, and architectural debt (`CODE-VERIFIED` at commit `fad9168`).

---

## Summary Index

| ID | Title | Category | Severity | Status |
|---|---|---|---|---|
| **ISS-001** | `bhxh_multi_period_rate` declared as `0.15`, hardcoded as `0.20` | Config Bug | **HIGH** | Open |
| **ISS-002** | Person Master ignores `birth_year_*`, `cccd_issue_*`, and `kinh_ethnicity_prob` | Config Drift | **MEDIUM** | Open |
| **ISS-003** | BHXH ignores `bhxh_salary_*` and `earliest_work_date` | Config Drift | **MEDIUM** | Open |
| **ISS-004** | Telecom ignores `telecom_plan_*`; `write_postgres` unused; 3 GT filenames hardcoded | Config Drift | **LOW** | Open |
| **ISS-005** | Vehicle Cell hardcodes `as_of` / `registration_start` and contains dead `issue_dates` RNG loop | Config / RNG | **MEDIUM** | Open |
| **ISS-006** | `gt_person_master.created_at` uses wall-clock `datetime.now()` | Reproducibility | **HIGH** | Open |
| **ISS-007** | CCCD 3-digit prefix coupled to `residence_province` instead of independent birthplace | Domain Semantics | **MEDIUM** | Open (`OD-05`) |
| **ISS-008** | 4 in-memory GT tables (`gt_telecom_customers`, `gt_subscriptions`, `gt_sim_cards`, `gt_insurance_records`) not exported | Ground Truth | **HIGH** | Open (`OD-04`) |
| **ISS-009** | `gt_identity_matches.csv` covers only `BHXH ∩ Telecom` first period (no Vehicle/Camera/negatives) | Ground Truth | **MEDIUM** | Open (`OD-03`) |
| **ISS-010** | Telecom hardcodes Viettel IMSI (`45204`) and single ICCID (`898401`) for all operators | Domain Semantics | **LOW** | Open |
| **ISS-011** | No synthetic noise, OCR error, missingness, or hard-negative generator | Benchmark Gap | **MEDIUM** | Open (`OD-06`) |
| **ISS-012** | Monolithic notebook coupling (~3,250 lines, global state, no `src/` package) | Architecture | **MEDIUM** | Open |
| **ISS-013** | Non-vectorized `src_bhxh.iterrows()` validation loops in Cell 14 | Performance | **MEDIUM** | Open |
| **ISS-014** | `.env.example` sets `WEBHOOK_STORAGE_MODE=memory`, overriding `COMPOSE_PROFILES=mongo` | Ops / Config | **MEDIUM** | Open |
| **ISS-015** | `GET /received` on `camera-webhook-api` lacks Bearer authentication | Security | **MEDIUM** | Open (`OD-07`) |
| **ISS-016** | `public.vehicle_registrations` missing secondary indexes on `owner_document_number` & `created_at` | Performance | **MEDIUM** | Open |
| **ISS-017** | `vehicle-api` and `camera-publisher` Docker containers run as `root` | Security | **LOW** | Open |
| **ISS-018** | No root `requirements.txt`/`pyproject.toml`; `services/vehicle_api` lacks pinned `requirements.txt` | Packaging | **MEDIUM** | Open |
| **ISS-019** | 3 unused reference JSONs & typo in `road_localtion/` path; hospital print double-counts | Hygiene | **LOW** | Open |
| **ISS-020** | Local working tree deleted `tests/`, `conftest.py`, `scripts/` relative to HEAD `fad9168` | Repo Hygiene | **MEDIUM** | Open (`OD-01`) |

---

## Detailed Issue Register

### ISS-001 — `bhxh_multi_period_rate` Declared `0.15` but Hardcoded `0.20`
- **Category / Severity:** Config Bug / **HIGH** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 01 L130 vs. Cell 14 L193) + `ARTIFACT-OBSERVED` (`42,099 / 35,000 = 1.2028` periods/person).
- **Root Cause:** Cell 14 evaluates `(bhxh_rng.random() < 0.20)` instead of `CONFIG["bhxh_multi_period_rate"]`.
- **Impact:** Operators configuring `bhxh_multi_period_rate` see zero effect; generated BHXH multiplicity silently contradicts declared config by +33% relative.
- **Recommended Resolution:** Replace `0.20` with `CONFIG["bhxh_multi_period_rate"]` and add a perturbation test verifying row counts shift accordingly.
- **Acceptance Criteria:** Setting `bhxh_multi_period_rate=0.0` yields exactly `len(src_bhxh) == len(bhxh_ids)`.
- **Related Docs:** [`CONFIGURATION.md`](CONFIGURATION.md), [`BUSINESS_RULES.md`](BUSINESS_RULES.md).

### ISS-002 — Person Master Bypasses `birth_year_*`, `cccd_issue_*`, and `kinh_ethnicity_prob`
- **Category / Severity:** Config Drift / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 01 L133–140 vs. Cell 05 L50–67, L119–125).
- **Current Behavior:** Hardcodes `date(1950, 1, 1)`, `date(2005, 12, 31)`, `date(2021, 1, 1)`, `date(2025, 12, 31)`, and reads ethnicity weights exclusively from `vietnam_ethnicities_reference.json`.
- **Recommended Resolution:** Wire `birth_year_min/max` and `cccd_issue_start/end` to `CONFIG`, and either remove `kinh_ethnicity_prob` from `LOGIC_CONFIG` or explicitly override the Kinh weight. Also guard `cccd_issue_start >= dob + 14y` if `birth_year_max` is raised.

### ISS-003 — BHXH Bypasses `bhxh_salary_*` and `earliest_work_date`
- **Category / Severity:** Config Drift / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 01 L128–129, L145 vs. Cell 14 L175, L225, L285).
- **Current Behavior:** Hardcodes `date(2010, 1, 1)`, `date(2026, 6, 1)` (single-period upper bound), and `randint(50, 300)`.
- **Impact:** Changing salary range or `earliest_work_date` has no effect; setting `birth_year_max >= 2009` crashes `random_date(earliest_start, date(2026, 6, 1))`.
- **Recommended Resolution:** Read `CONFIG["bhxh_salary_min_hundred_k"]`, `CONFIG["bhxh_salary_max_hundred_k"]`, `CONFIG["earliest_work_date"]`, and derive the single-period upper bound from `CONFIG["as_of_date"]`.

### ISS-004 — Telecom Plan Lists, `write_postgres`, and 3 Vehicle GT Filenames Bypassed
- **Category / Severity:** Config Drift / **LOW** | **Evidence:** `CODE-VERIFIED` (Cell 01 L122–124, L154, L155–165 vs. Cell 12 L91–102, Cell 20 L59–61).
- **Recommended Resolution:** Read `CONFIG["telecom_plan_types"]`, `CONFIG["telecom_prepaid_plans"]`, `CONFIG["telecom_postpaid_plans"]` in Cell 12; remove dead `write_postgres` or document deprecation; add `vehicles`, `vehicle_registrations`, `plate_assignments` keys to `SYSTEM_CONFIG["output_filenames"]`.

### ISS-005 — Vehicle Cell Hardcodes `as_of` & Contains Dead `issue_dates` RNG Loop
- **Category / Severity:** Config / RNG / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 10 L120–131, L184–185).
- **Current Behavior:** `issue_dates` consumes `len(owner_ids)` calls from `vehicle_rng` but is never read (L361 uses `owner["document_issue_date"]`). `as_of = date(2026, 10, 26)` bypasses `CONFIG["as_of_date"]`.
- **Impact:** Removing `issue_dates` without care changes the `vehicle_rng` output sequence (`REPRODUCIBILITY.md`).
- **Recommended Resolution:** Wire `as_of = CONFIG["as_of_date"]` and remove dead `issue_dates` during a scheduled seed-version bump.

### ISS-006 — Nondeterministic `created_at` in `gt_person_master.csv`
- **Category / Severity:** Reproducibility / **HIGH** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 05 L503).
- **Current Behavior:** Uses `datetime.now(timezone(timedelta(hours=7))).strftime("%d-%m-%Y %H:%M:%S")`.
- **Impact:** Two runs with identical `seed=42` produce different `gt_person_master.csv` hashes.
- **Recommended Resolution:** Derive `created_at` deterministically from `CONFIG["as_of_date"]` (or an explicit `CONFIG["generation_timestamp"]`).

### ISS-007 — CCCD Prefix Coupled to `residence_province` Instead of Birthplace
- **Category / Severity:** Domain Semantics / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 05 L399, L410, L478–487).
- **Current Behavior:** Forces `birth_province = place_of_origin_province = permanent_province = native_province = residence_province`, deriving CCCD digits 1–3 from `residence_province`.
- **Impact:** Eliminates realistic internal migration (where CCCD prefix reflects birthplace province while residence is Hanoi/HCMC).
- **Recommended Resolution:** Pending `OD-05`: add configurable `internal_migration_rate` separating `birth_province` (CCCD prefix) from `residence_province`.

### ISS-008 — Four Ground Truth Tables Built In-Memory but Not Exported
- **Category / Severity:** Ground Truth / **HIGH** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 12 L198–200, Cell 14 L354 vs. Cell 20 L49–65).
- **Current Behavior:** `gt_telecom_customers`, `gt_subscriptions`, `gt_sim_cards`, and `gt_insurance_records` are created and validated in memory but omitted from `export_queue`.
- **Impact:** Once noise is introduced into `identity_document_number`, downstream evaluators cannot map noisy BHXH/Telecom rows back to `person_id`.
- **Recommended Resolution:** Pending `OD-04`: export all four tables to `output/ground_truth/` via `export_queue` and `output_filenames`.

### ISS-009 — `gt_identity_matches.csv` Limited to `BHXH ∩ Telecom` First Period Positive Pairs
- **Category / Severity:** Ground Truth / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 18 L61–118).
- **Current Behavior:** Drops duplicate BHXH periods (`keep="first"`), excludes Vehicle and Camera linkages, and outputs only `EXACT_GROUND_TRUTH_MATCH`.
- **Recommended Resolution:** Pending `OD-03`: keep `gt_identity_matches.csv` backward-compatible or add complementary multi-source entity-cluster / hard-negative benchmark files.

### ISS-010 — Fixed IMSI (`45204`) and ICCID (`898401`) Prefixes Across All Telecom Operators
- **Category / Severity:** Domain Semantics / **LOW** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 12 L88–89).
- **Current Behavior:** Assigns Viettel's MNC (`45204`) and `898401` to VinaPhone, MobiFone, Vietnamobile, Gmobile, and MVNO SIMs.
- **Recommended Resolution:** Map `telco_operator` → proper MCC+MNC (`45204` Viettel, `45202` VinaPhone, `45201` MobiFone, `45205` Vietnamobile, `45207` Gmobile) via `vietnam_mobile_prefixes.json`.

### ISS-011 — Absence of Noise, OCR Error, Missingness, and Hard-Negative Generation
- **Category / Severity:** Benchmark Gap / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (entire `generate.ipynb`).
- **Impact:** Datasets currently evaluate exact-match pipelines only, not fuzzy matching, probabilistic linkage, or ANPR OCR error recovery.
- **Recommended Resolution:** Implement a dedicated deterministic post-projection noise/mutation layer in P2 (`ROADMAP.md`) after exporting full GT record-to-entity mappings (`ISS-008`).

### ISS-012 — Monolithic Notebook Architecture
- **Category / Severity:** Architecture / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb`, 3,250 lines, 10 code cells).
- **Impact:** Hard to unit-test individual generators, run in CI, or invoke from CLI without executing notebook globals.
- **Recommended Resolution:** Extract reusable pure functions into `src/` in P3 while keeping `generate.ipynb` as a thin interactive wrapper.

### ISS-013 — Non-Vectorized `iterrows()` Validation Loops in BHXH Cell 14
- **Category / Severity:** Performance / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 14 L424, L444, L490).
- **Impact:** Slows down 1M-row generation compared to vectorized Cell 16 (Camera) and Cell 18 (Identity Matches).
- **Recommended Resolution:** Replace `iterrows()` with vectorized pandas `.map()` and set-membership checks.

### ISS-014 — `.env.example` Sets `WEBHOOK_STORAGE_MODE=memory`, Overriding `COMPOSE_PROFILES=mongo`
- **Category / Severity:** Ops / Config / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`.env.example` L8–9 vs. `docker-compose.yml` L109).
- **Current Behavior:** `${WEBHOOK_STORAGE_MODE:-${COMPOSE_PROFILES:-memory}}` uses `WEBHOOK_STORAGE_MODE` first if non-empty. A user who copies `.env.example` and changes only `COMPOSE_PROFILES=mongo` starts MongoDB while Webhook stays in `memory` mode.
- **Recommended Resolution:** Comment out `WEBHOOK_STORAGE_MODE` in `.env.example` (so it cleanly follows `COMPOSE_PROFILES`), or update docs (done in `README.md` and `CONFIGURATION.md`).

### ISS-015 — Unauthenticated `GET /received` on `camera-webhook-api`
- **Category / Severity:** Security / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`services/camera_webhook_api/main.py` L207–212, L307–342).
- **Current Behavior:** `GET /received` returns counts and the last 5 full observation payloads without calling `check_auth()`.
- **Recommended Resolution:** Pending `OD-07`: add `check_auth(authorization)` to `GET /received` if callers are updated accordingly.

### ISS-016 — Missing Secondary Indexes on `public.vehicle_registrations`
- **Category / Severity:** Performance / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`database/loaders/load_vehicle_registration.ipynb` Cell 0 vs. `services/vehicle_api/main.py` L202–254).
- **Current Behavior:** Only `plate_number PRIMARY KEY` exists, while `vehicle_api` filters by `owner_document_number` (`cccd`) and `created_at` ranges.
- **Impact:** Full sequential table scans on CCCD and date-range queries at 1M rows.
- **Recommended Resolution:** Add `CREATE INDEX IF NOT EXISTS` on `(owner_document_number)` and `(created_at DESC, plate_number ASC)` in `load_vehicle_registration.ipynb`.

### ISS-017 — `vehicle-api` and `camera-publisher` Containers Run as `root`
- **Category / Severity:** Security / **LOW** | **Evidence:** `CODE-VERIFIED` (`services/vehicle_api/Dockerfile`, `services/camera_publisher/Dockerfile`).
- **Recommended Resolution:** Add non-root `appuser` matching `camera_query_api` and `camera_webhook_api`.

### ISS-018 — Missing Root Python Dependency Manifest & `vehicle_api/requirements.txt`
- **Category / Severity:** Packaging / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (root `requirements.txt` removed in `e7be6ee`; `services/vehicle_api/Dockerfile` installs unpinned packages).
- **Recommended Resolution:** Add `requirements.txt` (or `pyproject.toml`) at repo root for notebook dependencies and add pinned `services/vehicle_api/requirements.txt`.

### ISS-019 — Unused Reference Files, Directory Typo (`road_localtion`), and Hospital Print Double-Count
- **Category / Severity:** Hygiene / **LOW** | **Evidence:** `CODE-VERIFIED` (`generate.ipynb` Cell 03 L213–215, Cell 16 L53; `generator/data/reference/`).
- **Details:** `camera_managing_agencies.json`, `company_occupation_mapping.json`, and `VNR500_2025_theo_71_nganh_nghe.json` are unused at runtime; `road_localtion` is misspelled; `hospitals_by_province` indexes each province under 2 keys causing `total_hospitals` printout to show `240` instead of `120`.

### ISS-020 — Unstaged Working-Tree Deletion of `tests/`, `conftest.py`, and `scripts/`
- **Category / Severity:** Repo Hygiene / **MEDIUM** | **Evidence:** `CODE-VERIFIED` (`git status --short` shows 6 `D` entries against `fad9168`).
- **Impact:** Automated `pytest` suite and storage-switching shell scripts are absent locally until committed or restored (`OD-01`).

---

## Recently Resolved Audit Issues (Verified in `fad9168`)
The 5 operational audit issues addressed in commit `fad9168` are **CLOSED / VERIFIED**:
1. Camera Publisher fresh-DB startup crash → Fixed (`check_data_source_readiness`, HTTP 503 on `/start`).
2. RAM → MongoDB migration/replay safety → Fixed (`POST /publisher/replay` with `confirm=true` + Mongo mode check + `_id` dedup).
3. MongoDB optional profile & safe stopping → Fixed (`profiles: ["mongo"]` + documented stop procedure).
4. Camera Loader fragile `Path("../..")` → Fixed (dynamic marker scan in `load_camera_observation.ipynb`).
5. Legacy `camera-receiver` doc references & exposed dev passwords in `.env.example` → Fixed (further API param discrepancies in `README.md` reconciled in this documentation task).
