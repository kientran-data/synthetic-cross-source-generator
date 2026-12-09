---
title: Project Context and Domain Background
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Project Context

This document explains **why** `synthetic-cross-source-generator` exists, the problem domain it addresses, its business and technical objectives, non-goals, modeling assumptions, and unresolved product decisions.

---

## 1. Project Background & Problem Domain

Public-sector and enterprise data integration in Vietnam frequently requires linking citizen, customer, vehicle, and sensor records across independent administrative silos:

1. **Social & Health Insurance (`BHXH` / `BHYT`):** Employment participation episodes, insurance numbers, initial care hospitals, salaries, occupations, and employers.
2. **Mobile Telecommunications:** Customer profiles, contracts, SIM cards (MSISDN, ICCID, IMSI), plans, and activation timestamps.
3. **Vehicle Registrations:** Registered vehicle ownership, license plates, VIN/engine identifiers, registration dates, and contact details.
4. **AI Traffic Cameras (`ANPR`):** Spatiotemporal vehicle detections along urban road corridors (license plates, speeds, lanes, confidence scores, snapshot references).

Real datasets across these domains cannot be freely shared or used for algorithm benchmarking due to strict personal data privacy regulations and operational sensitivity. Conversely, naive random mock data fails to stress-test realistic linkage challenges such as Vietnamese naming conventions, 12-digit CCCD structure, the 2025 Vietnamese administrative reorganization (63 old provinces / 3 levels → 34 new provinces / 2 levels), multi-SIM ownership, multi-period employment, multi-vehicle ownership, and spatiotemporal vehicle trajectories.

---

## 2. Business & Technical Objectives

### Business Objectives (`DOCUMENTED` / `INFERRED`)
- Provide realistic, privacy-conscious, zero-PII-ingestion synthetic datasets tailored to Vietnamese identity and administrative semantics.
- Enable benchmarking and validation of cross-source data integration, entity resolution, record linkage, and streaming ingestion pipelines.
- Support live operational demonstrations via containerized REST APIs and webhook streaming (PostgreSQL → Publisher → Webhook → MongoDB or RAM).

### Technical Objectives (`CODE-VERIFIED` where implemented; `PROPOSED` where planned)
- **Canonical-first architecture (`CODE-VERIFIED`):** Generate clean canonical entities (`gt_person_master`, `gt_vehicles`, `gt_cameras`) before deriving source-specific views.
- **Exact multi-source overlap control (`CODE-VERIFIED`):** Guarantee exact counts across all 8 disjoint Venn regions of BHXH, Telecom, and Vehicle Registration.
- **Ground truth isolation (`CODE-VERIFIED`):** Prevent canonical internal IDs from leaking into operational source CSVs or HTTP payloads.
- **High-scale export & serving (`CODE-VERIFIED`):** Support scaling from 50K development datasets to 1M+ records via vectorized validation, vectorized identity match merges, PostgreSQL `COPY` loaders, and bounded-batch streaming.
- **Benchmark difficulty & noise (`PROPOSED` / `NOT IMPLEMENTED`):** Introduce deterministic typos, missingness, OCR errors, and hard-negative pairs for fuzzy/probabilistic matching benchmarks.

---

## 3. Target Users & Intended Use Cases

| Persona | Primary Use Case |
|---|---|
| **Data / ETL Engineers** | Test ingestion pipelines, schema contracts, PostgreSQL `COPY` loading, checkpointed streaming, and idempotent MongoDB ingestion. |
| **Entity Resolution Researchers** | Evaluate exact-match linkage pipelines today, and fuzzy/probabilistic/graph entity resolution once noise and full GT mappings are added. |
| **Backend & QA Engineers** | Test REST lookup APIs, rate-limited webhook consumers, FIFO RAM eviction, failure retries, and MongoDB backfill replay workflows. |
| **Solution Architects / Demos** | Run a self-contained local multi-source data lake + microservice stack via Docker Compose. |

---

## 4. Explicit Non-Goals

This project is **NOT**:
- An entity-resolution, deduplication, or record-linkage engine (it produces datasets and operational APIs *for* such systems).
- A repository of real citizen data or verified legal/regulatory registries (all individuals, vehicles, and camera detections are synthetic; reference catalogues carry explicit provenance caveats).
- A production high-availability microservice cluster (services bind to `127.0.0.1`, lack horizontal scaling/connection pooling, and `camera-publisher` is single-worker by design).
- A legally certified model of Vietnamese administrative or labor law (see [`BUSINESS_RULES.md`](BUSINESS_RULES.md) for simplifications and unverified rules).

---

## 5. Design Philosophy & Domain Constraints

- **Two-plane separation:** Heavy synthesis runs offline in Jupyter (`generate.ipynb`); operational serving runs in lightweight Docker containers (`services/*`).
- **Vietnam-specific semantics:**
  - UTF-8 NFC Vietnamese diacritics in names, occupations, employers, and addresses.
  - Dual administrative representation reflecting Vietnam's 2025 3-level (old: commune/district/63 provinces) to 2-level (new: commune/34 provinces) restructuring.
  - Standardized separator-free alphanumeric license plates (`[A-Z0-9]+`) and local Vietnam time (`Asia/Ho_Chi_Minh`, `UTC+7`) formatted as `DD-MM-YYYY HH:MM:SS` in exported CSVs and lookup API responses.
- **Separation of roles:** A registered vehicle owner (`registered_owner_person_id`) is not assumed to be the physical driver in an ANPR observation (`DATA_MODEL.md`).

---

## 6. Historical Evolution (`CODE-VERIFIED` via Git)

1. **2026-10-26 (`d8627c8`):** MVP generator notebook and initial reference datasets.
2. **2026-10-27 – 2026-10-30 (`ac5ff10`, `0822992`):** Full 4-source pipeline, standardized validation, 2025 administrative crosswalk, and OSM street candidates by ward.
3. **2026-11-01 (`c0a4b07`):** Performance overhaul for 1M-record scale—vectorized Camera AI integrity checks, O(1) direct vehicle selection, vectorized `pandas.merge` Identity Matches, and atomic CSV-only export.
4. **2026-11-09 (`e7be6ee`, `fad9168` on `deploy`):** Added Docker Compose stack, PostgreSQL 17, optional MongoDB 8, 2 loader notebooks, and 4 FastAPI microservices; relocated references to `generator/data/reference/`; resolved 5 operational audit issues (fresh-DB publisher startup, replay safety, optional MongoDB/RAM FIFO mode, dynamic loader root path, docs).

---

## 7. Key Assumptions & Unresolved Product Decisions (`OPEN DECISION`)

| ID | Topic | Current State | Open Question for Project Owner |
|---|---|---|---|
| **OD-01** | `tests/` and `scripts/` removal | Deleted in local working tree (still in `fad9168`) | Keep deleted for a minimal repo, or restore/relocate automated tests and ops scripts? |
| **OD-02** | `main` vs. `deploy` branch | `deploy` is 2 commits ahead of `main` (`e7be6ee`, `fad9168`) | Should `deploy` be merged into `main` as the primary development branch? |
| **OD-03** | Identity match manifest scope | `gt_identity_matches.csv` covers `BHXH ∩ Telecom` (first BHXH period only) | Expand to include all BHXH periods, Vehicle links, Camera links, and/or negative pairs? |
| **OD-04** | Export missing GT tables | `gt_telecom_customers`, `gt_subscriptions`, `gt_sim_cards`, `gt_insurance_records` are in-memory only | Export these 4 tables to `output/ground_truth/`? |
| **OD-05** | CCCD birthplace vs. residence | CCCD 3-digit prefix currently equals `residence_province` | Decouple `birth_province` (CCCD prefix) from `residence_province` to model internal migration? |
| **OD-06** | Noise & benchmark difficulty | Clean exact-match data only | Prioritize deterministic noise/OCR errors/hard negatives before or after modularizing `generate.ipynb`? |
| **OD-07** | Webhook `/received` auth | Currently unauthenticated | Require `Authorization: Bearer` on `GET /received` (may affect existing Postman/health scripts)? |
| **OD-08** | BHXH & Telecom DB/APIs | CSV-only today; only Vehicle & Camera are loaded into PostgreSQL | Are PostgreSQL loaders or APIs planned for BHXH and Telecom? |
