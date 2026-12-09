---
title: Ground Truth and Benchmark Semantics
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Ground Truth & Benchmark Semantics

Defines how canonical identity, source membership, record-to-entity mappings, match manifests, and leakage boundaries work in the current implementation (`CODE-VERIFIED`), and clarifies what benchmark capabilities exist today versus what remains unimplemented.

---

## 1. Canonical Identity Model

Every individual is instantiated once in `gt_person_master.csv` with an immutable internal key `person_id` (`P000001`…`P<N>`). All downstream operational sources (`src_social_insurance.csv`, `src_telecom_customers.csv`, `src_vehicle_registrations.csv`) copy attributes from `gt_person_master` and drop `person_id`. Vehicles are similarly anchored in `gt_vehicles.csv` (`vehicle_id`) and linked to owners via `gt_vehicle_registrations.csv` (`registered_owner_person_id`).

---

## 2. Source Membership vs. Record Multiplicity

`gt_source_membership.csv` operates at **person granularity** (1 row per `person_id`), partitioning the population into 8 disjoint regions via `allocate_source_membership_venn()` (Cell 05).

**Crucial distinction — Person-level overlap ≠ Source-row overlap:**
- At 50,000 persons:
  - `has_bhxh = True`: `35,000` persons → `42,099` BHXH rows (1–2 periods/person).
  - `has_telecom = True`: `25,000` persons → `32,432` Telecom rows (1–3 SIMs/person).
  - `has_vehicle_registration = True`: `12,500` persons → `50,000` Vehicle rows (mean 4.0 vehicles/owner).
  - `has_bhxh & has_telecom`: `15,000` persons → `19,418` rows in `gt_identity_matches.csv` (1 row per SIM).

---

## 3. Record-to-Entity Mappings: Exported vs. In-Memory Only (`CODE-VERIFIED`)

| Operational Source | Record Key | Canonical Entity Key | Mapping Table | Exported to `output/ground_truth/`? |
|---|---|---|---|---|
| `src_vehicle_registrations.csv` | `plate_number` | `vehicle_id`, `registered_owner_person_id` | `gt_plate_assignments.csv` + `gt_vehicle_registrations.csv` | **YES** |
| `src_camera_observation.csv` | `observation_id` | `vehicle_id`, `registered_owner_person_id`, `trip_id`, `camera_id` | `gt_camera_observations.csv` | **YES** |
| `src_telecom_customers.csv` | `sub_id`, `customer_id` | `person_id` | `gt_telecom_customers`, `gt_subscriptions`, `gt_sim_cards` | **NO (in-memory only, `ISS-008`)** — reconstructible today only because `identity_document_number` is clean/exact |
| `src_social_insurance.csv` | *(row index / composite)* | `person_id`, `insurance_record_id` | `gt_insurance_records` | **NO (in-memory only, `ISS-008`)** — reconstructible today only because `identity_document_number` is clean/exact |

> **Critical risk for future noise injection:** Today, downstream evaluators can still recover `person_id` for BHXH and Telecom by joining exact `identity_document_number` against `gt_person_master.csv`. **The moment noise/typos/missingness are added to `identity_document_number`, exported `gt_telecom_customers.csv`, `gt_subscriptions.csv`, and `gt_insurance_records.csv` become mandatory** to evaluate record linkage without ground-truth loss.

---

## 4. `gt_identity_matches.csv` Exact Grain & Join Semantics (Cell 18)

Cell 18 builds `gt_identity_matches.csv` via a 5-stage validated `pandas.merge` pipeline:
1. Filter `gt_source_membership` where `has_bhxh & has_telecom` → `matched_membership` (`15,000` persons).
2. Inner-join `gt_telecom_customers[["person_id", "customer_id"]]` (`validate="one_to_one"`).
3. Inner-join `src_telecom[["customer_id", "sub_id", "msisdn", "telco_operator"]]` (`validate="one_to_many"`).
4. Inner-join `gt_person_master` (`validate="many_to_one"`).
5. Left-join `src_bhxh.drop_duplicates(subset=["identity_document_number"], keep="first")[["identity_document_number", "insurance_number", "employer_name"]]` (`validate="many_to_one"`), asserting zero missing BHXH records.
6. Sort stably by `["person_id", "_source_order"]`, assign `sim_order = "SIM_1" | "SIM_2" | "SIM_3"`, and label every row `match_type = "EXACT_GROUND_TRUTH_MATCH"`.

### What This Prevents — and What It Leaves Out
- **No Cartesian explosion (`CODE-VERIFIED`):** Deduplicating `src_bhxh` to 1 representative row per `identity_document_number` prevents `N_SIMs × N_BHXH_periods` row multiplication.
- **Limitations (`CODE-VERIFIED`):**
  1. **Incomplete BHXH episode coverage:** For the ~20% of BHXH participants with 2 employment periods, the second BHXH row's `employer_name` is omitted from `gt_identity_matches.csv`.
  2. **Two-source scope only:** Covers only `BHXH ∩ Telecom`. Does **not** represent `BHXH ∩ Vehicle`, `Telecom ∩ Vehicle`, `Vehicle ↔ Camera`, or 3-way/4-way entity clusters.
  3. **Positive exact matches only:** Contains zero negative pairs and zero hard negatives.

---

## 5. Semantic Distinctions Across Relationship Types

| Relationship | Predicate | Meaning | Ground Truth Source |
|---|---|---|---|
| **Same-person identity equivalence** | `record_A.person_id == record_B.person_id` | Two records describe the same individual (e.g., BHXH ↔ Telecom) | `gt_person_master` + `gt_identity_matches` (partial) |
| **Vehicle ownership** | `vehicle_reg.registered_owner_person_id == person.person_id` | Person is the legal registered owner (1:N), NOT identity equivalence | `gt_vehicle_registrations.csv` |
| **Same-vehicle sighting** | `obs_A.vehicle_id == obs_B.vehicle_id` | Two ANPR detections captured the same physical vehicle | `gt_camera_observations.csv` |
| **Same-trip trajectory** | `obs_A.trip_id == obs_B.trip_id` | Sequential detections along one corridor passage | `gt_camera_observations.csv` |

---

## 6. Benchmark Evaluation Readiness (`CODE-VERIFIED`)

- **Precision, Recall, and F1 today:** Exporting only positive pairs in `gt_identity_matches.csv` does **not** make Precision or F1 mathematically impossible, provided the evaluator defines the **candidate universe** (e.g., all `(src_telecom.sub_id, src_social_insurance.insurance_number)` pairs) and derives true negatives from the complement of canonical entity mappings (`gt_person_master` + `gt_source_membership`).
- **What is available today:** Clean **exact-match baseline** benchmarking (deterministic exact keys across all 4 sources; spatiotemporal vehicle tracking across 20 cameras).
- **What requires future implementation (`NOT IMPLEMENTED`):**
  - Fuzzy/probabilistic matching benchmarks (name typos, missing diacritics, partial DOBs, old-vs-new address drift, OCR plate confusions like `0/O`, `8/B`, `5/S`).
  - Hard-negative generation (siblings/twins sharing surname, DOB, or address; recycled phone numbers; reassigned license plates).
  - Explicit exported record-to-entity mapping tables for BHXH and Telecom (`ISS-008`).

---

## 7. Ground Truth Isolation & Leakage Prevention (`CODE-VERIFIED`)

Enforced by assertions and whitelists across the pipeline:
- **Cell 10 (Vehicle):** `assert "person_id" not in src_vehicle_registration.columns`; `assert "vehicle_id" not in src_vehicle_registration.columns`.
- **Cell 12 (Telecom):** `assert "person_id" not in src_telecom.columns`.
- **Cell 14 (BHXH):** `assert not {"person_id", "insurance_record_id", "source_row_index"} & set(src_bhxh.columns)`.
- **Cell 16 (Camera):** `BANNED_SOURCE_COLUMNS = {"vehicle_id", "registered_owner_person_id", "person_id", "trip_id"}` asserted absent from `src_camera_observation`.
- **Camera Publisher (`services/camera_publisher/main.py`):** Explicitly selects only the 21-column `SOURCE_COLS` whitelist from PostgreSQL; never uses `SELECT *`.
- **Camera Webhook (`services/camera_webhook_api/main.py`):** Rejects any payload whose key set differs from exact `SOURCE_FIELDS` (`422 Unprocessable Entity`).

**Subtle leakage caveat (`INFERRED`):** Because `customer_id`, `sub_id`, `contract_id`, `sim_serial`, `imsi`, `vin_token`, `engine_token`, and `observation_id` use sequential counters generated in `person_id` / sorted-time order, evaluators must **not** use synthetic sequential IDs as ML matching features.
