---
title: Project Glossary
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Glossary

Shared technical, entity-resolution, and Vietnamese domain terminology used across `synthetic-cross-source-generator`.

---

## 1. Entity Resolution & Synthetic Data Terms

| Term | Project-Specific Definition |
|---|---|
| **Entity** | A distinct real-world-modeled object (e.g., one Person, one Vehicle, one Camera) represented canonically in `output/ground_truth/`. |
| **Record** | A single row in an operational source table (`output/sources/*.csv`), PostgreSQL table, or MongoDB collection representing an observation, registration, subscription, or employment episode of an entity. |
| **Canonical Identity** | The authoritative internal identifier assigned to an entity in ground truth (`person_id`, `vehicle_id`, `camera_id`, `trip_id`). Forbidden in operational source datasets and APIs. |
| **Source Identity** | An identifier exposed within an operational domain (`identity_document_number`, `insurance_number`, `customer_id`, `sub_id`, `msisdn`, `plate_number`, `observation_id`). |
| **Ground Truth (GT)** | Clean, authoritative entity tables, membership flags, and linkage labels stored in `output/ground_truth/` for evaluation only. |
| **Entity Resolution (ER)** | Identifying which records across one or more sources refer to the same real-world entity. |
| **Record Linkage** | Matching records belonging to the same entity across distinct operational datasets (e.g., BHXH ↔ Telecom). |
| **Match Predicate** | The formal rule defining when two records match (e.g., same `person_id` for identity equivalence; same `vehicle_id` for ANPR vehicle re-identification). |
| **Positive Pair** | Two records confirmed by ground truth to satisfy the match predicate (currently exported for `BHXH ∩ Telecom` in `gt_identity_matches.csv`). |
| **Hard Negative** | Two records belonging to *different* entities that share deceptive similarities (e.g., same surname, DOB, or address) — **not yet implemented**. |
| **Candidate Universe** | The well-defined set of all record pairs considered by an evaluator when computing Precision, Recall, and F1. |
| **Data Leakage** | Accidental exposure of canonical GT IDs, match labels, or evaluation-only metadata inside operational source features (`output/sources/` or API responses). |
| **Cardinality** | Numerical relationship between entities (e.g., 1 Person : 1–3 SIMs; 1 Person : 1–2 BHXH periods; 1 Owner : ≥1 Vehicles; 1 Trip : 1–4 Camera Observations). |
| **Source Membership** | Binary flags (`has_bhxh`, `has_telecom`, `has_vehicle_registration`) in `gt_source_membership.csv` indicating which operational sources include a given `person_id`. |
| **Coverage** | Fraction of canonical population `total_persons` appearing in a given source (`bhxh_coverage_rate`, `telecom_coverage_rate`, `vehicle_owner_rate`). |
| **Overlap** | Cross-source intersection size. **Warning:** `bhxh_telecom_overlap_rate` uses `N` (`total_persons`) as denominator, whereas `bhxh_vehicle_*`, `telecom_vehicle_*`, and `bhxh_telecom_vehicle_*` use `V` (vehicle owners) as denominator. |
| **Deterministic Generation** | Producing identical outputs given the same code, `CONFIG`, `seed`, reference catalogues, and runtime environment (currently broken only by `gt_person_master.created_at` using `datetime.now()`). |
| **Missingness** | Absent/null attribute values—either naturally semantic (e.g., `document_expiry_date` at age ≥58, `valid_to` for active registrations) or synthetically injected (**not yet implemented**). |
| **Noise** | Synthetic corruptions (typos, OCR plate errors, diacritic drops, address variations) applied after projecting from canonical truth (**not yet implemented**). |

---

## 2. Vietnamese Domain & Telecom/Transport Acronyms

| Term | Vietnamese / Full Name | Project Usage & Format |
|---|---|---|
| **CCCD** | *Căn cước công dân* / *Thẻ Căn cước* (Citizen Identity Card) | 12-digit string `[prov_3][century_gender_1][yy_2][rand_6]`. Issued before `2024-07-01` by `Cục Cảnh sát QLHC về TTXH`; on/after `2024-07-01` by `Bộ Công an` (Law on Identification 2023). |
| **BHXH** | *Bảo hiểm xã hội* (Social Insurance) | 10-digit unique `insurance_number` per insured person; operational table `src_social_insurance.csv` (1–2 employment periods/person). |
| **BHYT** | *Bảo hiểm y tế* (Health Insurance) | `health_insurance_number`: 10-digit (equals BHXH number) for start dates `>= 2021-04-01` (Decision 1666/QĐ-BHXH); 15-character legacy format for `< 2021-04-01` (Decision 1351/QĐ-BHXH). |
| **KCB** | *Khám chữa bệnh* (Medical Examination & Treatment) | Used in `initial_care_facility` / `medical_facility_code` (initial BHYT healthcare registration hospital). |
| **ĐVHC** | *Đơn vị hành chính* (Administrative Unit) | Vietnam's 2025 restructuring: 3-level old (`commune_old`, `district_old`, 63 `province_old`) ↔ 2-level new (`commune_new`, 34 `province_new`). |
| **VNR500** | Top 500 Largest Enterprises in Vietnam | Source of corporate employer names in `employer_occupation_rules.json` (742 combined civilian/police/military employers). |
| **ANPR** | Automatic Number Plate Recognition | AI traffic camera detection simulated in `src_camera_observation.csv` across 20 cameras on 4 Hanoi/HCMC roads. |
| **MSISDN** | Mobile Station International Subscriber Directory Number | 10-digit domestic Vietnamese mobile number (`0[prefix_2][7_digits]`), convertible to ITU-T E.164 (`+84...`). |
| **IMSI** | International Mobile Subscriber Identity | 15-digit SIM subscriber ID (`45204...` in current implementation). |
| **ICCID** | Integrated Circuit Card Identifier (`sim_serial`) | 19-digit physical SIM serial (`898401...` in current implementation). |
| **VIN** | Vehicle Identification Number (`vin_token`) | 17-character unique synthetic vehicle identifier (`<5-char prefix>I<11-digit seq>`). |

---

## 3. Operational & Streaming Terms

| Term | Project-Specific Definition |
|---|---|
| **Keyset Pagination** | `camera_publisher` queries PostgreSQL using `WHERE (source_updated_at, observation_id) > (cursor_updated_at, cursor_observation_id)` for O(log N) incremental batch reads. |
| **Idempotency-Key** | Required HTTP header on `POST /api/camera/events`: equals `observation_id` for single events, or `batch-<sha256("\x1f".join(ids))>` for batch requests. |
| **FIFO Eviction** | In Webhook `memory` mode, when `len(seen_id_order) > MEMORY_MAX_SEEN_IDS`, the oldest ID is evicted via `popleft()` and `evicted_ids` increments. |
| **Replay** | Explicit operator action (`POST /publisher/replay` with `confirm=true`) resetting `camera_publisher_state` cursor to `NULL` to backfill all PostgreSQL observations into MongoDB (deduplicated via `_id = observation_id`). |
