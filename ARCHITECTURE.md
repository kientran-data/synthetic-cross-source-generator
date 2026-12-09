---
title: System Architecture
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# System Architecture

This document describes the **AS-IS architecture** (`CODE-VERIFIED` at commit `fad9168`), distinguishes it from **intended design goals** and **recommended future architecture**, and documents system boundaries, data flows, and structural weaknesses.

---

## 1. Architectural Goals (`DOCUMENTED` / `PROPOSED`)

- **Canonical-first synthesis:** Generate clean ground-truth entities before projecting them into source-specific schemas.
- **Ground truth isolation:** Strictly separate operational source datasets/APIs from canonical IDs (`person_id`, `vehicle_id`, `trip_id`, match manifests).
- **Controlled cross-source overlap:** Mathematically exact 3-way Venn partitioning across BHXH, Telecom, and Vehicle Registration.
- **Operational simulation:** Mirror realistic downstream consumption via PostgreSQL bulk ingestion, query APIs, stateful batch streaming with checkpoints/retries, and optional NoSQL webhook persistence.
- **Deterministic reproducibility:** Independent seeded RNG streams per pipeline stage.

---

## 2. AS-IS Architecture (`CODE-VERIFIED`)

The current system has **two loosely coupled planes** bridged by CSV files on disk (`output/sources/`):

1. **Batch Synthesis Plane (Local Jupyter Notebook):** A single monolithic notebook (`generator/notebooks/generate.ipynb`, 10 code cells) reads 16 of the 19 reference catalogues under `generator/data/reference/`, builds in-memory `pandas.DataFrame` objects, validates them inline, and atomically writes 12 CSV files to `output/`.
2. **Operational Serving & Streaming Plane (Docker Compose + Loader Notebooks):** Two loader notebooks bulk-copy two of the four sources (`src_vehicle_registrations.csv`, `src_camera_observation.csv`) into PostgreSQL 17. Four single-file FastAPI microservices serve queries, stream camera observations with checkpointing, and ingest webhook events into either bounded RAM or optional MongoDB 8.

### System Context Diagram (AS-IS)

```mermaid
flowchart TB
    REF["Reference Catalogues (generator/data/reference/, 19 files)"]
    GEN["Data Generator Notebook (generator/notebooks/generate.ipynb)"]
    SRC_CSV["Operational Source CSVs (output/sources/*.csv, 4 files)"]
    GT_CSV["Ground Truth CSVs (output/ground_truth/*.csv, 8 files)"]

    L_VEH["Vehicle Loader Notebook (load_vehicle_registration.ipynb)"]
    L_CAM["Camera Loader Notebook (load_camera_observation.ipynb)"]

    PG[("PostgreSQL 17 (:5432, postgres_data)")]
    MONGO[("MongoDB 8 Optional (:27017, mongo_data)")]

    V_API["Vehicle Lookup API (:8000)"]
    CQ_API["Camera Query API (:8002)"]
    PUB["Camera Publisher (:8001, --workers 1)"]
    WH["Camera Webhook API (:8080)"]
    RAM["Bounded RAM Cache (FIFO IDs + last 5 events)"]

    REF --> GEN
    GEN --> SRC_CSV
    GEN --> GT_CSV

    SRC_CSV -->|"src_vehicle_registrations.csv"| L_VEH
    SRC_CSV -->|"src_camera_observation.csv"| L_CAM
    L_VEH -->|"COPY STDIN"| PG
    L_CAM -->|"COPY STDIN"| PG

    PG -->|"SELECT"| V_API
    PG -->|"SELECT"| CQ_API
    PG <-->|"SELECT batches / UPDATE checkpoint"| PUB
    PUB -->|"POST /api/camera/events (Idempotency-Key + Bearer)"| WH

    WH -.->|"WEBHOOK_STORAGE_MODE=memory"| RAM
    WH -.->|"WEBHOOK_STORAGE_MODE=mongo"| MONGO
```

> **Note:** `src_social_insurance.csv` (BHXH) and `src_telecom_customers.csv` (Telecom), along with all 8 `output/ground_truth/*.csv` files, are **not** loaded into PostgreSQL or exposed by any microservice in the AS-IS system.

---

## 3. End-to-End Data Generation Pipeline (AS-IS)

`generator/notebooks/generate.ipynb` executes strictly sequentially across 10 code cells:

```mermaid
flowchart LR
    C01["Cell 01: Config (USER/DERIVED/DEFAULT/LOGIC/SYSTEM_CONFIG)"] --> C03["Cell 03: Load Reference (16 active files, crosswalk, OSM streets)"]
    C03 --> C05["Cell 05: Person Master (Venn membership + gt_person_master)"]
    C05 --> C08["Cell 08: Membership Audit (Verify 8 disjoint Venn regions)"]
    C08 --> C10["Cell 10: Vehicle and Reg (gt_vehicles, gt_vehicle_registrations, gt_plate_assignments, src_vehicle)"]
    C10 --> C12["Cell 12: Telecom (gt_telecom_customers*, gt_subscriptions*, gt_sim_cards*, src_telecom)"]
    C12 --> C14["Cell 14: BHXH/BHYT (gt_insurance_records*, src_bhxh)"]
    C14 --> C16["Cell 16: Camera AI (gt_cameras, gt_camera_observations, src_camera_observation)"]
    C16 --> C18["Cell 18: Identity Matches (Vectorized BHXH intersect Telecom -> df_matches)"]
    C18 --> C20["Cell 20: CSV Export (Atomic write of 12 CSVs, UTF-8-SIG)"]
```

*\*Tables marked with an asterisk (`gt_telecom_customers`, `gt_subscriptions`, `gt_sim_cards`, `gt_insurance_records`) exist only in notebook memory and are **not** exported in Cell 20 (`ISS-008`).*

### Execution Sequence & Component Responsibilities

| Stage | Location | Primary Responsibility | Key Outputs |
|---|---|---|---|
| 1. Config & Path Resolution | `generate.ipynb` Cell 01 | Resolves `PROJECT_ROOT`/`ROOT`, loads `hobbies.json`, merges 5 config dicts into `CONFIG`, seeds base `rng`. | `CONFIG`, `OUTPUT_DIR`, `cleaned_hobbies` |
| 2. Reference Ingestion | `generate.ipynb` Cell 03 | Loads names, ethnicities, 63 old & 34 new provinces, 3,321 wards, old-new crosswalk, OSM streets, mobile prefixes, BLS jobs, VNR500/police/military rules, 120 hospitals. | In-memory lookup dicts |
| 3. Canonical Person & Venn Allocation | `generate.ipynb` Cell 05 | Runs `allocate_source_membership_venn()` (`seed+4`), generates `total_persons` records with CCCD, phones, emails, dual old/new addresses, occupation, ethnicity, ID dates. | `gt_person_master`, `gt_source_membership` |
| 4. Membership Verification | `generate.ipynb` Cell 08 | Asserts exact match between 8 disjoint Venn regions and `membership_targets`. | Console summary |
| 5. Vehicles & Registrations | `generate.ipynb` Cell 10 | Allocates `total_vehicles` across `owner_ids` (≥1 per owner), generates normalized plates, VIN/engine tokens, colors, timestamps. | `gt_vehicles`, `gt_vehicle_registrations`, `gt_plate_assignments`, `src_vehicle_registration` |
| 6. Telecom | `generate.ipynb` Cell 12 | Generates 1 customer per `has_telecom` person and 1–3 SIM subscriptions (75/20/5%), reusing primary phone for SIM 1. | `gt_telecom_customers`, `gt_subscriptions`, `gt_sim_cards`, `src_telecom` |
| 7. BHXH/BHYT | `generate.ipynb` Cell 14 | Generates 1–2 non-overlapping employment insurance periods per `has_bhxh` person using 5-rule employer-occupation matching and time-aware BHYT card codes. | `gt_insurance_records`, `src_bhxh` |
| 8. Camera AI & ANPR | `generate.ipynb` Cell 16 | Loads 20-camera OSM road catalog (`camera_road_catalog.json`), simulates single- and multi-camera trips using O(1) direct vehicle selection with validity/cooldown constraints, runs vectorized trip validation. | `gt_cameras`, `gt_camera_observations`, `src_camera_observation` |
| 9. Identity Match Manifest | `generate.ipynb` Cell 18 | Vectorized pandas merges building BHXH ∩ Telecom exact matches (1 row per `(person_id, sub_id)`, first BHXH period only). | `df_matches` |
| 10. Atomic CSV Export | `generate.ipynb` Cell 20 | Writes 12 CSVs via temp file + `os.replace` (`*_new.csv` fallback on Windows file lock). | 4 files in `output/sources/`, 8 in `output/ground_truth/` |

---

## 4. Microservices & Streaming Architecture (AS-IS)

```mermaid
sequenceDiagram
    participant Admin as Operator / Script
    participant Pub as camera-publisher (:8001)
    participant PG as PostgreSQL (:5432)
    participant WH as camera-webhook-api (:8080)
    participant DB as MongoDB (:27017) or RAM

    Admin->>Pub: POST /publisher/start (X-Admin-Key)
    Pub->>PG: check_data_source_readiness()
    alt Table missing or invalid schema
        Pub-->>Admin: 503 Service Unavailable
    else Ready
        Pub->>PG: UPDATE camera_publisher_state SET status='running', epoch=epoch+1
        Pub-->>Admin: 200 {"status":"running"}
        loop worker_loop()
            Pub->>PG: SELECT bounded batch (max 25 req x records_per_request) WHERE cursor gt last
            Pub->>WH: POST /api/camera/events (Idempotency-Key + Bearer, max 3 retries)
            WH->>DB: Insert with _id=observation_id (Mongo) or FIFO set (RAM)
            DB-->>WH: inserted_count, duplicates
            WH-->>Pub: 200 ok accepted_count inserted_count duplicates
            Pub->>PG: UPDATE cursor and sent_count WHERE id=1 AND epoch=E AND status=running
        end
    end
```

### Microservice Architectural Properties (`CODE-VERIFIED`)
- **Database connection model:** All PostgreSQL services (`vehicle_api`, `camera_query_api`, `camera_publisher`) open a fresh `psycopg.connect()` per request/operation (no connection pool).
- **Concurrency & checkpoint safety:** `camera_publisher` enforces `--workers 1`, uses `SELECT ... FOR UPDATE` on state mutations, and guards checkpoint advances with an optimistic `epoch` counter. On partial failure across concurrent batches, the cursor advances only through the **contiguous** fully-accepted prefix (at-least-once delivery).
- **SSRF protection:** `camera_publisher.verify_target()` validates `http`/`https`, forbids embedded credentials/queries/fragments, blocks HTTP unless `PUBLISHER_ALLOW_HTTP=true`, and enforces an explicit `PUBLISHER_ALLOWED_HOSTS` allowlist.
- **Webhook decoupling:** `docker-compose.yml` intentionally omits `depends_on: mongodb` on `camera-webhook-api` so the service runs standalone in `memory` mode; in `mongo` mode, its lifespan retries MongoDB `ping` up to 30 times (2s interval = 60s max).

---

## 5. System Boundaries & Constraints

- **No cross-source matching engine:** This repository generates data and simulates source APIs; entity resolution/linkage models live downstream.
- **Localhost binding:** All Docker host port mappings bind exclusively to `127.0.0.1` (`docker-compose.yml`).
- **Single-node scale:** Notebook generation is memory-bound (holds all DataFrames in RAM simultaneously); tested up to 1,000,000 rows in prior runs (`DOCUMENTED` in commit `c0a4b07`), currently configured for 50,000 rows.
- **No horizontal scaling for Publisher:** Singleton checkpoint row (`id = 1`) prohibits multiple replicas/workers.

---

## 6. Known Architectural Weaknesses (`CODE-VERIFIED`)

1. **Monolithic notebook coupling (`ISS-012`):** All generation, validation, and export logic resides in one 3,250-line notebook with shared global state and no importable Python package (`src/`).
2. **Configuration-code drift (`ISS-001`–`ISS-004`):** Multiple parameters declared in `LOGIC_CONFIG` and `SYSTEM_CONFIG` are bypassed by hardcoded literals inside generator cells.
3. **Missing root dependency manifest (`ISS-018`):** Notebook Python dependencies are not pinned in a root `requirements.txt` or `pyproject.toml`, and `services/vehicle_api/` lacks its own `requirements.txt`.
4. **Partial DB/API coverage:** Only Vehicle and Camera sources are loaded into PostgreSQL; BHXH and Telecom remain CSV-only.
5. **No connection pooling & missing Vehicle indexes (`ISS-016`):** `vehicle_registrations` has no secondary indexes on `owner_document_number` or `created_at` despite `vehicle_api` filtering on both.
6. **Clean-only synthesis (`ISS-011`):** Absence of a deterministic noise/mutation layer limits benchmark realism for fuzzy matching and OCR error evaluation.

---

## 7. Intended vs. Recommended Future Architecture (`PROPOSED`)

> **Important:** The structure below is **PROPOSED** and does **not** exist in the repository today.

```text
PROPOSED FUTURE MODULAR ARCHITECTURE (NOT IMPLEMENTED):
src/
├── config/          # Validated Pydantic/YAML config loader (single source of truth)
├── reference/       # Typed reference catalogue loaders with checksum manifests
├── entities/        # Canonical Person, Vehicle, Camera, Membership generators
├── sources/         # Projectors for BHXH, Telecom, Vehicle, Camera
├── noise/           # Deterministic corruption, missingness, OCR error & hard-negative engine
├── ground_truth/    # Unified record-to-entity mappings & multi-source pair/cluster builders
├── export/          # Atomic CSV/Parquet writers + run manifest (seed, git SHA, config hash)
└── cli.py           # Reproducible CLI entry point (leaving notebook as thin exploration wrapper)
```

See [`docs/ROADMAP.md`](docs/ROADMAP.md) and [`docs/adr/README.md`](docs/adr/README.md) for migration priorities and architectural decision records.

---

## 8. Related Documentation

- [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) — Entity definitions and ERD
- [`docs/DATA_CONTRACTS.md`](docs/DATA_CONTRACTS.md) — Exact CSV, SQL, MongoDB, and HTTP schemas
- [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) — Complete configuration inventory
- [`docs/GROUND_TRUTH.md`](docs/GROUND_TRUTH.md) — Identity linkage and leakage boundaries
- [`docs/REPOSITORY_MAP.md`](docs/REPOSITORY_MAP.md) — File and cell inventory
- [`docs/adr/README.md`](docs/adr/README.md) — Architecture Decision Records
