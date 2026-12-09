---
title: AI Coding Agent Master Instructions
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# AGENTS.md — Master Engineering Instructions for AI Agents

This file is the canonical entry point for AI coding agents working in `synthetic-cross-source-generator`. Follow these rules before inspecting code, proposing edits, or reporting completion.

## 1. Mission and Scope

**Project:** Synthetic Cross-Source Identity Data Generator (Vietnam).
Generates configurable, mostly deterministic, entirely synthetic multi-source Vietnamese datasets (Social/Health Insurance BHXH/BHYT, Mobile Telecom, Vehicle Registrations, and AI Camera/ANPR Observations) with isolated ground truth, plus PostgreSQL loaders and four Dockerized FastAPI microservices (`vehicle_api`, `camera_query_api`, `camera_publisher`, `camera_webhook_api`) with optional MongoDB persistence.

**Out of scope:** Ingesting real individual-level personal data, implementing an entity-resolution/matching engine, or claiming legal/statistical certification.

## 2. Recommended Reading Order

1. **Bootstrap (Layer 1):** `AGENTS.md` (this file) → [`README.md`](README.md) → [`docs/AI_HANDOFF.md`](docs/AI_HANDOFF.md)
2. **Architecture & Navigation (Layer 2):** [`ARCHITECTURE.md`](ARCHITECTURE.md) → [`docs/REPOSITORY_MAP.md`](docs/REPOSITORY_MAP.md)
3. **Task-specific deep dives (Layer 3–4):** Use the routing table below instead of loading every document.

### Task-Based Documentation Routing

| Task | Read These Documents First |
|---|---|
| Understand project & scope | [`README.md`](README.md), [`docs/PROJECT_CONTEXT.md`](docs/PROJECT_CONTEXT.md), [`ARCHITECTURE.md`](ARCHITECTURE.md) |
| Resume ongoing work | [`docs/AI_HANDOFF.md`](docs/AI_HANDOFF.md), [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md), [`docs/ROADMAP.md`](docs/ROADMAP.md) |
| Locate files / notebook cells | [`docs/REPOSITORY_MAP.md`](docs/REPOSITORY_MAP.md) |
| Change generation or service config | [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md), [`docs/REPRODUCIBILITY.md`](docs/REPRODUCIBILITY.md) |
| Modify schemas or APIs | [`docs/DATA_CONTRACTS.md`](docs/DATA_CONTRACTS.md), [`docs/DATA_DICTIONARY.md`](docs/DATA_DICTIONARY.md), [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) |
| Add a new data source | [`ARCHITECTURE.md`](ARCHITECTURE.md), [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md), [`docs/DATA_CONTRACTS.md`](docs/DATA_CONTRACTS.md), [`docs/GROUND_TRUTH.md`](docs/GROUND_TRUTH.md) |
| Change identity linkage / GT | [`docs/GROUND_TRUTH.md`](docs/GROUND_TRUTH.md), [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md), [`docs/BUSINESS_RULES.md`](docs/BUSINESS_RULES.md) |
| Implement noise / mutations | [`docs/GROUND_TRUTH.md`](docs/GROUND_TRUTH.md), [`docs/REPRODUCIBILITY.md`](docs/REPRODUCIBILITY.md), [`docs/TESTING.md`](docs/TESTING.md) |
| Update reference catalogues | [`docs/REFERENCE_DATA.md`](docs/REFERENCE_DATA.md), [`docs/BUSINESS_RULES.md`](docs/BUSINESS_RULES.md) |
| Fix a bug or debug runtime | [`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md), [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md), [`docs/TESTING.md`](docs/TESTING.md) |
| Check privacy / security rules | [`docs/SECURITY_PRIVACY.md`](docs/SECURITY_PRIVACY.md) |

Full index: [`docs/INDEX.md`](docs/INDEX.md).

## 3. Repository Entry Points (`CODE-VERIFIED`)

- **Data Generator:** `generator/notebooks/generate.ipynb` (21 cells: 10 code cells executing sequentially).
- **Database Loaders:** `database/loaders/load_vehicle_registration.ipynb`, `database/loaders/load_camera_observation.ipynb`.
- **Docker Orchestration:** `docker-compose.yml` + `.env` (template: `.env.example`).
- **FastAPI Microservices (Python 3.13-slim containers):**
  - `services/vehicle_api/main.py` — Port `8000` (Vehicle lookup, PostgreSQL)
  - `services/camera_publisher/main.py` — Port `8001` (Stateful batch streamer, PostgreSQL → HTTP)
  - `services/camera_query_api/main.py` — Port `8002` (Camera observation lookup, PostgreSQL)
  - `services/camera_webhook_api/main.py` — Port `8080` (Webhook receiver, bounded RAM or MongoDB)

## 4. Source-of-Truth Rules

1. **Current source code** defines implemented behavior, not intended behavior. When code contradicts configuration declarations, documentation, or domain rules, document or fix the discrepancy explicitly—never silently assume intent matches implementation.
2. **Generated CSV artifacts** in `output/` (`ARTIFACT-OBSERVED`) may be stale relative to code or PostgreSQL volumes; verify timestamps and row counts before relying on them.
3. **Working-tree state** takes precedence over historical commits. At `last_verified`, `conftest.py`, `scripts/`, and `tests/` exist in `HEAD` (`fad9168`) but are deleted in the local working tree—preserve user working-tree changes unless explicitly instructed otherwise.
4. **Canonical entity truth** originates exclusively in `gt_person_master`, `gt_source_membership`, `gt_vehicles`, `gt_vehicle_registrations`, `gt_plate_assignments`, and `gt_cameras`.

## 5. Technology Stack (`CODE-VERIFIED`)

- **Generation & Loaders:** Python 3.13, Jupyter Notebook (`.ipynb`), `pandas`, `numpy`, `psycopg` (v3), `python-dotenv`, stdlib (`random`, `json`, `csv`, `unicodedata`, `datetime`, `decimal`, `pathlib`, `zoneinfo`). Note: No root `requirements.txt` or `pyproject.toml` exists yet.
- **Services:** FastAPI (`>=0.115,<1`), Uvicorn (`>=0.30,<1`), `psycopg[binary]` (`>=3.2,<4`), `httpx` (`>=0.27,<1`), `pymongo` (`>=4.11,<5.0`), `python-dotenv`.
- **Infrastructure:** Docker Compose, PostgreSQL 17 (`postgres:17`), MongoDB 8 (`mongo:8`, optional `mongo` profile).

## 6. Non-Negotiable Engineering Invariants

1. **Synthetic-only data:** Never ingest real individual-level personal data. Never commit real credentials, `.env`, or unnecessary raw records.
2. **Ground truth isolation:** Never expose `person_id`, `vehicle_id`, `registered_owner_person_id`, `trip_id`, `insurance_record_id`, `source_row_index`, or match labels in `output/sources/*.csv` or in API payloads (`camera_publisher` enforces explicit `SOURCE_COLS`).
3. **Configuration-first:** Drive business parameters from `CONFIG` (or `.env` for services). Do **not** add new hardcoded constants that bypass declared `CONFIG` keys (see [`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md) for existing violations).
4. **Deterministic randomness:** Always use dedicated `random.Random(CONFIG["seed"] + offset)` streams—never global `random.*` or `datetime.now()` for data fields. Preserve existing RNG consumption order unless seed-breaking change is approved (see [`docs/REPRODUCIBILITY.md`](docs/REPRODUCIBILITY.md)).
5. **Identifier & formatting integrity:** Treat CCCD (12 digits), MSISDN (10 digits), BHXH (10 digits), BHYT (10 or 15 chars), ward/province codes, and tax tokens strictly as **strings** (`dtype=str`) to preserve leading zeros. License plates are uppercase alphanumeric `[A-Z0-9]+` with no separators. Exported datetimes use `%d-%m-%Y %H:%M:%S` (Vietnam time, no timezone suffix); pure dates use ISO `YYYY-MM-DD`.
6. **Backward compatibility:** Never silently rename files, columns, API routes, query parameters, or `Idempotency-Key` semantics (`observation_id` for single; `batch-<sha256('\x1f'.join(ids))>` for batch) without explicit approval.
7. **Single-worker publisher constraint:** `camera-publisher` MUST run with `--workers 1` because `public.camera_publisher_state` holds a singleton checkpoint row (`id = 1`).
8. **Data safety:** Never drop PostgreSQL tables, delete Docker volumes (`postgres_data`, `mongo_data`), or overwrite existing database tables automatically.

## 7. Mandatory Implementation Workflow

1. **Inspect before proposing:** Read the actual code, config, and contracts in scope before editing. Prefer reusing existing utilities and patterns.
2. **Impact analysis:** Identify affected notebook cells, RNG streams, CSV schemas, PostgreSQL/MongoDB tables, and API contracts before making edits.
3. **Minimal coherent change:** Make the smallest clean change that solves the task. Avoid unrelated refactoring, unsolicited renames (e.g., preserve `road_localtion` and `src_camera_observation.csv` spelling unless migration is approved), or adding unrequested dependencies.
4. **Validate honestly:** Run relevant checks (inline notebook assertions, `docker compose config --quiet`, unit tests if present, API smoke tests). **Never report unexecuted tests as passing.** State clearly what was tested and what was not run.
5. **State assumptions & open decisions:** Flag unresolved product/architecture choices rather than guessing silently.
6. **Synchronize documentation:** Update affected docs using the matrix below.

## 8. Documentation Synchronization Matrix

| Change Type | Documents to Update |
|---|---|
| New/removed/renamed file or module | [`docs/REPOSITORY_MAP.md`](docs/REPOSITORY_MAP.md), [`ARCHITECTURE.md`](ARCHITECTURE.md) |
| Architectural or service topology change | [`ARCHITECTURE.md`](ARCHITECTURE.md), new ADR in [`docs/adr/`](docs/adr/README.md) |
| New or modified config / `.env` key | [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md), `.env.example`, [`docs/TESTING.md`](docs/TESTING.md) |
| CSV, DB, or HTTP schema change | [`docs/DATA_CONTRACTS.md`](docs/DATA_CONTRACTS.md), [`docs/DATA_DICTIONARY.md`](docs/DATA_DICTIONARY.md) |
| Entity or relationship change | [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md), [`docs/GROUND_TRUTH.md`](docs/GROUND_TRUTH.md) |
| Domain/generation rule change | [`docs/BUSINESS_RULES.md`](docs/BUSINESS_RULES.md), [`docs/TESTING.md`](docs/TESTING.md) |
| Reference catalogue update | [`docs/REFERENCE_DATA.md`](docs/REFERENCE_DATA.md), [`docs/BUSINESS_RULES.md`](docs/BUSINESS_RULES.md) |
| Seed or RNG stream change | [`docs/REPRODUCIBILITY.md`](docs/REPRODUCIBILITY.md), [`docs/TESTING.md`](docs/TESTING.md) |
| Bug fix or newly discovered issue | [`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md), [`CHANGELOG.md`](CHANGELOG.md) |
| Feature completion or milestone | [`README.md`](README.md), [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md), [`docs/ROADMAP.md`](docs/ROADMAP.md), [`docs/AI_HANDOFF.md`](docs/AI_HANDOFF.md), [`CHANGELOG.md`](CHANGELOG.md) |
| Security or privacy change | [`docs/SECURITY_PRIVACY.md`](docs/SECURITY_PRIVACY.md), `AGENTS.md` |

## 9. Restrictions on Destructive & High-Risk Changes

Require explicit user approval before:
- Modifying or breaking CSV column names/order, PostgreSQL/MongoDB schemas, or REST API contracts.
- Changing `CONFIG` defaults or RNG stream consumption order (breaks seed reproducibility).
- Deleting or resetting `postgres_data` / `mongo_data` volumes or truncating database tables.
- Adding new Python or container dependencies.
- Running `git reset`, `git rebase`, `git push --force`, or modifying commit history.

## 10. Definition of Done

A task is complete only when:
- Requested changes are implemented with minimal scope and preserve all Section 6 invariants.
- Applicable validation/tests have been executed and actual results reported honestly.
- Affected documentation files (Section 8) are updated and internal links resolve.
- Working tree contains no unintended changes, temporary files, or exposed secrets.
- Remaining risks, unverified assumptions, and open decisions are stated clearly.
