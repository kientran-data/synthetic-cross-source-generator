---
title: Changelog
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Changelog

All notable changes in this repository reconstructed strictly from available Git commit history (`git log`, branch `deploy`, HEAD `fad9168`). No Git release tags exist as of `2026-11-26`; historical reconstruction is limited to commit messages and diffs.

---

## [Unreleased]

### Documentation
- Added comprehensive AI-first repository documentation system: `AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `docs/INDEX.md`, `docs/AI_HANDOFF.md`, full Layer 2–4 specifications under `docs/`, and Architecture Decision Records under `docs/adr/`.
- Reconciled `README.md` with actual microservice implementations (corrected Vehicle API and Camera Query API parameter names, documented storage mode env precedence, and aligned current implementation status).

### Working Tree Notes (Uncommitted User Changes Preserved)
- Local working tree contains unstaged deletions of `conftest.py`, `scripts/replay_to_mongo.sh`, `scripts/switch_storage_mode.sh`, `tests/test_camera_publisher.py`, `tests/test_camera_webhook_api.py`, and `tests/test_loader_path.py` (originally committed in `fad9168`).

---

## Commit `fad9168` — 2026-11-09 (`deploy`)
**Summary:** `fix: resolve 5 audit issues in camera streaming and deployment architecture`

### Added
- `POST /publisher/replay` endpoint and `check_data_source_readiness()` in `services/camera_publisher/main.py` requiring explicit `confirm=true` and verifying Webhook `mongodb` storage mode before checkpoint reset.
- Helper scripts `scripts/switch_storage_mode.sh` and `scripts/replay_to_mongo.sh` (later deleted locally in working tree).
- Automated `pytest` suite (`conftest.py`, `tests/test_camera_publisher.py`, `tests/test_camera_webhook_api.py`, `tests/test_loader_path.py`; later deleted locally in working tree).

### Changed
- `services/camera_publisher/main.py`: Graceful startup on fresh PostgreSQL when `public.camera_observations` does not yet exist; exposed `data_source` readiness in `/publisher/status`; rejected `/publisher/start` with HTTP `503` when source is unready.
- `services/camera_webhook_api/main.py`: Added optional bounded RAM storage mode (`WEBHOOK_STORAGE_MODE=memory`, `MEMORY_MAX_SEEN_IDS` FIFO eviction, last 5 events), exposed `storage` field in `/health` and `/received`.
- `docker-compose.yml`: Made `mongodb` optional via `profiles: ["mongo"]`, removed hard `depends_on: mongodb` from `camera-webhook-api`, wired `WEBHOOK_STORAGE_MODE` and `MEMORY_MAX_SEEN_IDS`.
- `database/loaders/load_camera_observation.ipynb`: Replaced fragile `Path("../..")` with dynamic project-root marker discovery (`docker-compose.yml` + `output/sources`).
- `.env.example` & `README.md`: Removed real placeholder keys and legacy `camera-receiver` references; documented new microservices and storage modes.

---

## Commit `e7be6ee` — 2026-11-09 (`deploy`)
**Summary:** `feat: add microservices architecture and docker deployment configuration`

### Added
- `docker-compose.yml` and `.env.example` for PostgreSQL 17, MongoDB 8, and 4 FastAPI microservices.
- `services/vehicle_api/`, `services/camera_publisher/`, `services/camera_query_api/`, and `services/camera_webhook_api/`.
- PostgreSQL loader notebooks: `database/loaders/load_vehicle_registration.ipynb` and `database/loaders/load_camera_observation.ipynb`.

### Changed
- Relocated reference datasets from `data/reference/` to `generator/data/reference/`.
- Updated `generator/notebooks/generate.ipynb` (standardized alphanumeric license plates, `DD-MM-YYYY HH:MM:SS` datetimes, and 5-block config structure).
- Expanded `.gitignore` (added `output/`, `.env`, `scratch/`, large OSM files).

### Removed
- Root `requirements.txt`, `diagram.png`, legacy notebooks (`check_data.ipynb`, `read_open_street_map.ipynb`, `test_srouce.ipynb`), OSM preprocessing scripts (`generator/scripts/*.py`), GeoJSON/HTML road previews, and versioned CSVs (`*_v1.0.1.csv`).

---

## Commit `c0a4b07` — 2026-11-01 (`main`)
**Summary:** `perf: optimize camera validation and identity matching export`

### Changed
- Vectorized Camera AI trip sequencing validation and direct O(1) vehicle selection in `generator/notebooks/generate.ipynb`.
- Replaced per-person loop in Identity Matches with vectorized `pandas.merge` and split Build Identity Matches (Cell 18) from CSV-only atomic Export (Cell 20).

---

## Commit `0822992` — 2026-10-30 (`main`)
**Summary:** `feat: integrate administrative address catalog and generator references`

### Added
- Integrated 2025 Vietnam administrative crosswalk (`administrative_crosswalk_old_new.json`) and OSM street candidates by ward (`street_candidates_by_ward.json`) into the generator.

---

## Commit `ac5ff10` — 2026-10-27 (`main`)
**Summary:** `feat: hoàn thiện pipeline sinh dữ liệu đa nguồn và bộ kiểm thử chuẩn hóa`

### Added
- Completed multi-source generation pipeline (BHXH/BHYT, Telecom, Vehicle Registration, Camera AI) and standardized validation checks.

---

## Commit `d8627c8` — 2026-10-26 (`main`)
**Summary:** `feat: implement synthetic cross-source data generator MVP and reference datasets`

### Added
- Initial MVP generator notebook and Vietnamese reference catalogues (names, ethnicities, provinces, mobile prefixes, jobs, hospitals, vehicles).

---

## Commit `aaa8075` — 2026-10-26 (`main`)
**Summary:** `Initial commit`

### Added
- Initial repository creation.
