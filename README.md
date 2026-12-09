---
title: Synthetic Cross-Source Identity Data Generator (Vietnam)
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Synthetic Cross-Source Identity Data Generator (Vietnam)

An end-to-end synthetic data generation and streaming platform modeling interconnected Vietnamese entities across four operational domains—**Social/Health Insurance (BHXH/BHYT)**, **Mobile Telecommunications**, **Vehicle Registrations**, and **AI Traffic Camera (ANPR) Observations**—backed by isolated ground-truth tables, PostgreSQL loaders, and four Dockerized FastAPI microservices with optional MongoDB persistence.

> **New AI Agent?** Start with [`AGENTS.md`](AGENTS.md) and [`docs/AI_HANDOFF.md`](docs/AI_HANDOFF.md).  
> **Looking for specific docs?** See [`docs/INDEX.md`](docs/INDEX.md).

---

## 1. Problem Statement & Intended Use Cases

Evaluating Entity Resolution (ER), Record Linkage, and Cross-Source Identity Correlation pipelines requires realistic multi-source datasets with known ground truth, controlled overlap, and domain-authentic identifiers—without exposing real citizen PII.

This repository provides:
- **Synthetic multi-source CSV datasets** (`output/sources/`) paired with canonical ground-truth tables (`output/ground_truth/`).
- **Database loaders** (`database/loaders/`) to bulk-import Vehicle Registrations and Camera Observations into PostgreSQL 17.
- **Operational APIs** (`services/`) simulating real-world Vehicle lookup, Camera history query, stateful Camera event streaming (Publisher), and a Webhook receiver supporting either bounded in-memory RAM mode or durable MongoDB 8 persistence.

**Intended users:** Data engineers, entity-resolution researchers, ETL/streaming developers, and QA teams testing ingestion pipelines.

---

## 2. Current Implementation Status (`CODE-VERIFIED`)

| Capability | Status | Evidence |
|---|---|---|
| Canonical Person Master + 3-way Venn source membership | **IMPLEMENTED** | `generator/notebooks/generate.ipynb` (Cells 01–08) |
| 4 Source Generators (Vehicle, Telecom, BHXH/BHYT, Camera AI) | **IMPLEMENTED** | `generator/notebooks/generate.ipynb` (Cells 10–16) |
| Vectorized BHXH ∩ Telecom Identity Match Manifest | **IMPLEMENTED** | `generator/notebooks/generate.ipynb` (Cell 18) |
| Atomic CSV Export (12 files: 4 sources + 8 ground truth) | **IMPLEMENTED** | `generator/notebooks/generate.ipynb` (Cell 20) |
| PostgreSQL 17 Bulk Loaders (Vehicle & Camera) | **IMPLEMENTED** | `database/loaders/*.ipynb` |
| Vehicle Lookup API (`:8000`) & Camera Query API (`:8002`) | **IMPLEMENTED** | `services/vehicle_api/`, `services/camera_query_api/` |
| Stateful Camera Publisher (`:8001`) with Replay & Readiness | **IMPLEMENTED** | `services/camera_publisher/main.py` |
| Camera Webhook API (`:8080`) with RAM FIFO / MongoDB 8 | **IMPLEMENTED** | `services/camera_webhook_api/main.py` |
| Source-specific Noise, Typos, OCR Errors & Hard Negatives | **NOT IMPLEMENTED** | All source records currently copy exact canonical fields |
| Modular Python Package / CLI / Automated CI | **NOT IMPLEMENTED** | Generation runs strictly inside `generate.ipynb` |
| Operational Helper Scripts & Unit Test Suite | **PARTIAL / LOCAL STATE** | Committed in `fad9168` (`scripts/`, `tests/`, `conftest.py`), currently deleted in local working tree |

See [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md) and [`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md) for full details.

---

## 3. Technology Stack

- **Data Generation & Loaders:** Python 3.13, Jupyter Notebook, `pandas`, `numpy`, `psycopg` (v3), `python-dotenv`.
- **Microservices:** FastAPI, Uvicorn, `psycopg[binary]`, `httpx`, `pymongo`, Pydantic.
- **Infrastructure:** Docker Compose, PostgreSQL 17 (`postgres:17`), MongoDB 8 (`mongo:8`, optional `mongo` profile).

---

## 4. Minimal Repository Structure

```text
synthetic-cross-source-generator/
├── AGENTS.md                         # Master instructions for AI coding agents
├── ARCHITECTURE.md                   # System architecture (AS-IS vs Intended vs Future)
├── README.md                         # Project entry point (this file)
├── CONTRIBUTING.md                   # Contribution guidelines
├── CHANGELOG.md                      # Evidence-based change history
├── docker-compose.yml                # 6-service Docker stack (Postgres, Mongo optional, 4 APIs)
├── .env.example                      # Environment variable template (no real secrets)
├── docs/                             # Comprehensive AI-first knowledge base (see docs/INDEX.md)
├── generator/
│   ├── notebooks/generate.ipynb      # Main multi-source synthetic data generator (21 cells)
│   └── data/reference/               # 19 reference catalogues (names, geography, jobs, roads, etc.)
├── database/loaders/
│   ├── load_vehicle_registration.ipynb
│   └── load_camera_observation.ipynb
├── services/
│   ├── vehicle_api/                  # Port 8000: Vehicle registration lookup API
│   ├── camera_publisher/             # Port 8001: Stateful Postgres -> Webhook streamer
│   ├── camera_query_api/             # Port 8002: Camera observation history query API
│   └── camera_webhook_api/           # Port 8080: Webhook receiver (RAM or MongoDB)
└── output/                           # Gitignored generated CSVs (sources/ and ground_truth/)
```

Full navigation and cell/function inventory: [`docs/REPOSITORY_MAP.md`](docs/REPOSITORY_MAP.md).

---

## 5. Prerequisites & Installation

### Prerequisites
- **Docker Desktop / Docker Engine** with Docker Compose v2 (for databases and microservices).
- **Python 3.11+** (tested on Python 3.13) + **Jupyter** (for running generator and loader notebooks locally).

### Python Environment for Notebooks
There is currently no root `requirements.txt` (`ISS-018`). Install the packages imported by the notebooks into a virtual environment:

```bash
python -m venv .venv
# Activate (.venv\Scripts\activate on Windows or source .venv/bin/activate on Linux/macOS)
pip install pandas numpy "psycopg[binary]" python-dotenv jupyter
```

### Environment Configuration
Copy `.env.example` to `.env` and replace all placeholder passwords/keys (minimum 16 characters for API keys and admin keys):

```bash
cp .env.example .env
```

> **Storage Mode Precedence Note:** In `docker-compose.yml`, `WEBHOOK_STORAGE_MODE` resolves as `${WEBHOOK_STORAGE_MODE:-${COMPOSE_PROFILES:-memory}}`. Because `.env.example` explicitly sets `WEBHOOK_STORAGE_MODE=memory`, switching to MongoDB mode requires setting **both** `COMPOSE_PROFILES=mongo` and `WEBHOOK_STORAGE_MODE=mongo` (or unsetting `WEBHOOK_STORAGE_MODE`). See [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md).

---

## 6. Quick Start & Execution Workflow

### Step 1 — Generate Synthetic Datasets
1. Open `generator/notebooks/generate.ipynb` in Jupyter / VS Code.
2. Adjust `USER_CONFIG` in **Cell 01** if desired (current default: `50_000` persons, `50_000` vehicles, `50_000` camera observations, `seed=42`).
3. Execute **all cells sequentially from top to bottom** (Cells 01 → 20).
4. Outputs are written atomically (UTF-8 with BOM) to `output/sources/` (4 CSVs) and `output/ground_truth/` (8 CSVs).

### Step 2 — Start Infrastructure & Microservices
Validate Compose config and start services:

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

| Service | Container | Host Port | Mode / Notes |
|---|---|---|---|
| PostgreSQL 17 | `synthetic-postgres` | `127.0.0.1:5432` | Always started |
| Vehicle Lookup API | `vehicle-api` | `127.0.0.1:8000` | Read-only PostgreSQL query |
| Camera Publisher | `camera-publisher` | `127.0.0.1:8001` | Starts safely even before data import (`--workers 1`) |
| Camera Query API | `camera-query-api` | `127.0.0.1:8002` | Read-only PostgreSQL query |
| Camera Webhook API | `camera-webhook-api` | `127.0.0.1:8080` | `memory` (default) or `mongo` |
| MongoDB 8 | `synthetic-mongodb` | `127.0.0.1:27017` | Optional (`COMPOSE_PROFILES=mongo`) |

### Step 3 — Import CSVs into PostgreSQL
Run both loader notebooks sequentially (can be launched from repository root or `database/loaders/`):
1. `database/loaders/load_vehicle_registration.ipynb` → populates `public.vehicle_registrations` (28 columns).
2. `database/loaders/load_camera_observation.ipynb` → populates `public.camera_observations` (21 columns) and creates query/publisher indexes.

Both loaders refuse to overwrite non-empty tables.

### Step 4 — Verify & Stream Events via APIs (`CODE-VERIFIED`)

```bash
# 1. Check Webhook storage mode ("memory" or "mongodb")
curl http://localhost:8080/health

# 2. Check Camera Publisher readiness (requires X-Admin-Key)
curl -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" http://localhost:8001/publisher/status

# 3. Configure Publisher target and rate (e.g., 5 req/s x 20 records/req = 100 obs/s)
curl -X POST http://localhost:8001/publisher/config \
  -H "Content-Type: application/json" \
  -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" \
  -d '{"target_url":"http://camera-webhook-api:8080/api/camera/events","requests_per_second":5,"records_per_request":20,"reset_checkpoint":false}'

# 4. Start / Stop streaming
curl -X POST -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" http://localhost:8001/publisher/start
curl -X POST -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" http://localhost:8001/publisher/stop

# 5. Replay all historical events from PostgreSQL into MongoDB (requires Webhook in mongo mode)
curl -X POST http://localhost:8001/publisher/replay \
  -H "Content-Type: application/json" \
  -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" \
  -d '{"confirm":true}'

# 6. Query Vehicle Registrations (filters: plate_number, cccd, created_at_from, created_at_to, limit, offset)
curl -H "X-API-Key: $VEHICLE_API_KEY" "http://localhost:8000/api/v1/vehicles?plate_number=30A12345&limit=20&offset=0"

# 7. Query Camera Observations (filters: camera_id [required], observed_at_from, observed_at_to, limit, offset)
curl -H "X-API-Key: $CAMERA_QUERY_API_KEY" "http://localhost:8002/api/v1/camera/observations?camera_id=CAM_HN_PVD_01&limit=20&offset=0"
```

### Switching Webhook Storage Mode (RAM ↔ MongoDB)
- **RAM → MongoDB:** Set `COMPOSE_PROFILES=mongo` and `WEBHOOK_STORAGE_MODE=mongo` in `.env`, then run `docker compose up -d --build`. Previous RAM events are ephemeral; call `POST /publisher/replay` with `{"confirm": true}` to backfill PostgreSQL history into MongoDB (deduplicated via `_id = observation_id`).
- **MongoDB → RAM:** Stop the Publisher first, set `COMPOSE_PROFILES=` and `WEBHOOK_STORAGE_MODE=memory` in `.env`, then run:
  ```bash
  docker compose --profile mongo stop mongodb
  docker compose up -d --force-recreate camera-webhook-api
  ```
  Stopping the container preserves the `mongo_data` Docker volume intact.

---

## 7. Generated Outputs (`ARTIFACT-OBSERVED` — 50,000-scale snapshot)

- **Operational Sources (`output/sources/`):** `src_social_insurance.csv` (26 cols), `src_telecom_customers.csv` (32 cols), `src_vehicle_registrations.csv` (28 cols), `src_camera_observation.csv` (21 cols).
- **Ground Truth (`output/ground_truth/`):** `gt_person_master.csv` (40 cols), `gt_source_membership.csv` (4 cols), `gt_vehicles.csv` (8 cols), `gt_vehicle_registrations.csv` (6 cols), `gt_plate_assignments.csv` (9 cols), `gt_cameras.csv` (24 cols), `gt_camera_observations.csv` (26 cols), `gt_identity_matches.csv` (14 cols).

Full schemas and column definitions: [`docs/DATA_CONTRACTS.md`](docs/DATA_CONTRACTS.md) and [`docs/DATA_DICTIONARY.md`](docs/DATA_DICTIONARY.md).

---

## 8. Testing & Validation

- **Inline Notebook Assertions:** Cells 05, 08, 10, 12, 14, 16, and 18 of `generate.ipynb` enforce schema, key uniqueness, formatting, Venn counts, employer-occupation rules, and vectorized camera trip sequencing checks on every run.
- **Automated Unit Tests:** A 17-test `pytest` suite was added in commit `fad9168` (`tests/test_camera_publisher.py`, `tests/test_camera_webhook_api.py`, `tests/test_loader_path.py`) but is currently deleted in the local working tree. See [`docs/TESTING.md`](docs/TESTING.md) for full details and API/Docker verification commands.

---

## 9. Key Known Limitations

1. **Clean exact-match data only:** No noise, typos, OCR errors, or hard negatives are generated yet.
2. **Several `LOGIC_CONFIG` keys are bypassed by hardcoded values** in `generate.ipynb` (e.g., `bhxh_multi_period_rate=0.15` vs hardcoded `0.20`, `birth_year_min/max`, `cccd_issue_start/end`, `bhxh_salary_*`, `telecom_plan_*`).
3. **Partial nondeterminism:** `gt_person_master.created_at` uses wall-clock `datetime.now()`.
4. **In-memory GT tables not exported:** `gt_telecom_customers`, `gt_subscriptions`, `gt_sim_cards`, and `gt_insurance_records` are built during generation but omitted from CSV export.
5. **Unauthenticated `GET /received`:** Camera Webhook's inspection endpoint does not enforce Bearer authentication.

Full issue register: [`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md).

---

## 10. Documentation Navigation

| Document | Purpose |
|---|---|
| [`AGENTS.md`](AGENTS.md) | Actionable engineering rules & routing for AI agents |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | System architecture, Mermaid diagrams, AS-IS vs Future |
| [`docs/INDEX.md`](docs/INDEX.md) | Master index and role-based reading paths |
| [`docs/AI_HANDOFF.md`](docs/AI_HANDOFF.md) | Compact AI session bootstrap context |
| [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) | Full config parameter audit (declared vs effective) |
| [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) | Domain entities, keys, cardinalities, ERD |
| [`docs/DATA_CONTRACTS.md`](docs/DATA_CONTRACTS.md) | CSV, DB, and HTTP API interface specifications |
| [`docs/GROUND_TRUTH.md`](docs/GROUND_TRUTH.md) | Identity linkage, Venn allocation, leakage rules |
| [`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md) | Verified bugs, discrepancies, and technical debt |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Incremental P0–P3 engineering roadmap |
| [`docs/API_STANDARD.md`](docs/API_STANDARD.md) | Standardized BHXH & Camera v2 query API contract |
| [`docs/SCHEMA_INITIALIZATION.md`](docs/SCHEMA_INITIALIZATION.md) | One-shot PostgreSQL schema, index & read-only role bootstrap |
| [`docs/NODE_GATEWAY.md`](docs/NODE_GATEWAY.md) | Central authenticated NODE Gateway API & routing spec |
| [`docs/NETWORK_SECURITY.md`](docs/NETWORK_SECURITY.md) | 5-network Docker isolation, port restrictions & secure delivery mode |
| [`docs/S3_OBJECT_STORAGE.md`](docs/S3_OBJECT_STORAGE.md) | Private MinIO object storage, bucket initializer & manual CSV uploader |
| [`docs/BATCH_DELIVERY_API.md`](docs/BATCH_DELIVERY_API.md) | Telecom & Vehicle batch listing, metadata, streaming download & SHA-256 |
| [`docs/OUT_CONSUMER.md`](docs/OUT_CONSUMER.md) | Independent OUT Consumer CLI (Gateway-only retrieval for all 4 sources) |
| [`docs/OUT_DATABASE.md`](docs/OUT_DATABASE.md) | Optional independent OUT PostgreSQL 17 persistence & snapshot schemas |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Contribution rules and Definition of Done |
| [`CHANGELOG.md`](CHANGELOG.md) | Git-verified repository history |
