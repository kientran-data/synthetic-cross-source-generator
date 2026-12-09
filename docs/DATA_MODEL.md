---
title: Domain Data Model
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Domain Data Model

Defines the canonical entities, identifiers, relationships, cardinalities, lifecycles, and source projections implemented in `generator/notebooks/generate.ipynb` (`CODE-VERIFIED`).

---

## 1. Entity Relationship Diagram (AS-IS Canonical & Operational Model)

```mermaid
erDiagram
    GT_PERSON_MASTER ||--|| GT_SOURCE_MEMBERSHIP : "has membership flags"
    GT_PERSON_MASTER ||--o| GT_TELECOM_CUSTOMERS : "0..1 customer account (in-memory*)"
    GT_TELECOM_CUSTOMERS ||--|{ GT_SUBSCRIPTIONS : "1..3 subscriptions (in-memory*)"
    GT_SUBSCRIPTIONS ||--|| GT_SIM_CARDS : "1..1 SIM card (in-memory*)"
    GT_PERSON_MASTER ||--o{ GT_INSURANCE_RECORDS : "0..2 BHXH episodes (in-memory*)"
    GT_PERSON_MASTER ||--o{ GT_VEHICLE_REGISTRATIONS : "0..N registered owner"
    GT_VEHICLES ||--|| GT_VEHICLE_REGISTRATIONS : "1..1 current registration"
    GT_VEHICLES ||--|| GT_PLATE_ASSIGNMENTS : "1..1 current plate"
    GT_VEHICLES ||--o{ GT_CAMERA_OBSERVATIONS : "0..N ANPR sightings"
    GT_CAMERAS ||--o{ GT_CAMERA_OBSERVATIONS : "0..N detections"
    GT_PERSON_MASTER ||--o{ GT_IDENTITY_MATCHES : "BHXH ∩ Telecom (1 row / SIM)"
```

*\*Entities marked `(in-memory*)` are constructed in `generate.ipynb` but not exported to CSV in Cell 20 (`ISS-008`).*

---

## 2. Core Identity Distinctions (Mandatory Semantics)

To avoid conflating distinct real-world concepts in entity resolution or graph construction:

1. **Person (`person_id`) ≠ Identity Document (`identity_document_number`):** Currently 1:1 in `gt_person_master` (each person receives one unique 12-digit CCCD), though conceptually a person could renew documents over a lifetime.
2. **Person (`person_id`) ≠ Telecom Customer (`customer_id`) ≠ Subscription (`sub_id`) ≠ SIM (`sim_id`):** One person has 0 or 1 `customer_id`; each customer has 1–3 `sub_id` subscriptions (75% / 20% / 5%); each subscription maps 1:1 to a `contract_id`, `sim_id`, `msisdn`, `sim_serial`, and `imsi`.
3. **Person (`person_id`) ≠ Insurance Episode (`insurance_record_id`):** Each BHXH participant has 1 unique 10-digit `insurance_number`, but may have 1 or 2 non-overlapping employment episodes (`src_social_insurance` rows) with different employers and start dates.
4. **Person (`person_id`) ≠ Vehicle (`vehicle_id`) ≠ Registration (`vehicle_registration_id`) ≠ Plate (`plate_assignment_id`):** A vehicle owner owns ≥1 vehicle (at 50K vehicles / 12.5K owners, mean = 4.0 vehicles/owner). Currently each vehicle has exactly 1 active registration (`valid_to = NaT`) and 1 active plate (`valid_to = NaT`).
5. **Registered Owner ≠ Driver / Passenger:** `gt_camera_observations.registered_owner_person_id` records the **registered owner** of the detected vehicle. An ANPR camera observation detects a **license plate/vehicle** at a point in space-time; it does **not** prove the registered owner was physically driving or present.

---

## 3. Canonical Entity Inventory (`CODE-VERIFIED`)

| Entity | Canonical Key | Exported Table | Granularity | Relationships & Cardinality | Lifecycle / Temporal Validity | Source Representation |
|---|---|---|---|---|---|---|
| **Person** | `person_id` (`P000001`…) | `gt_person_master.csv` | 1 row / person | Root entity (`N = total_persons`); unique `identity_document_number`, `phone_number`, `email` | DOB `1950–2005`; CCCD issued `2021–2025`, expiry per Law 2023 age milestones (14/25/40/60, `None` at ≥58) | Projected into `src_social_insurance`, `src_telecom_customers`, `src_vehicle_registrations` (without `person_id`) |
| **Source Membership** | `person_id` | `gt_source_membership.csv` | 1 row / person | 1:1 with Person; 3 booleans (`has_bhxh`, `has_telecom`, `has_vehicle_registration`) | Static snapshot | Ground truth only |
| **Telecom Customer** | `customer_id` (`C000001`…) | *(in-memory `gt_telecom_customers`)* | 1 row / telecom person | 1:1 with `has_telecom=True` Person; 1:1..3 with Subscription | Static | Denormalized onto `src_telecom_customers.csv` |
| **Subscription** | `subscription_id` / `sub_id` (`SUB000001`…) | *(in-memory `gt_subscriptions`)* | 1 row / SIM subscription | N:1 to Customer; 1:1 to SIM Card; unique `msisdn`, `contract_id` | `valid_from = sim_activated_at` (`2024-01-01`..`as_of_date`), `valid_to = NaT` | 1 row per `sub_id` in `src_telecom_customers.csv` |
| **SIM Card** | `sim_id` (`SIM000001`…) | *(in-memory `gt_sim_cards`)* | 1 row / SIM | 1:1 with Subscription; unique `sim_serial` (19d), `imsi` (15d) | `sim_activated_at` | Denormalized onto `src_telecom_customers.csv` |
| **Insurance Participation** | `insurance_record_id` (`IR000001`…) | *(in-memory `gt_insurance_records`)* | 1 row / BHXH period | N:1 to `has_bhxh=True` Person (1 or 2 rows); 1 `insurance_number` per person | Non-overlapping `[valid_from, valid_to)` in GT; `insurance_end_date` intentionally omitted from `src_social_insurance.csv` | 1 row per episode in `src_social_insurance.csv` |
| **Employer** | `(employer_name, employer_tax_token)` | *(reference `employer_occupation_rules.json`)* | 742 entities (705 civilian, 20 military, 17 police) | 1:N with Insurance Participation | Static catalogue | Denormalized columns on `src_social_insurance.csv` & `gt_identity_matches.csv` |
| **Vehicle** | `vehicle_id` (`V000001`…) | `gt_vehicles.csv` | 1 row / vehicle | 1:1 with Vehicle Registration & Plate Assignment; unique `vin_token` (17ch), `engine_token` | `manufacture_year` from `vehicles.json` | Projected into `src_vehicle_registrations.csv` (without `vehicle_id`) |
| **Vehicle Registration** | `vehicle_registration_id` (`REG000001`…) | `gt_vehicle_registrations.csv` | 1 row / registration | 1:1 with Vehicle; N:1 to `has_vehicle_registration=True` Person | `valid_from` in `2026-01-01`..`2026-10-26`; `valid_to = NaT` (no transfers modeled) | Projected into `src_vehicle_registrations.csv` + `public.vehicle_registrations` |
| **Plate Assignment** | `plate_assignment_id` (`PA000001`…) | `gt_plate_assignments.csv` | 1 row / plate | 1:1 with Vehicle; unique normalized `plate_number` | `valid_from = registered_at`; `valid_to = NaT` | Projected into `src_vehicle_registrations.csv` & `src_camera_observation.csv` |
| **Camera** | `camera_id` (`CAM_*`) | `gt_cameras.csv` | 1 row / camera (20 total) | 4 corridors (2 Hanoi, 2 HCMC) × 5 cameras; unique `camera_id`, `location_code` | `installation_date = 2025-06-15`, `status = ACTIVE` | Static metadata denormalized onto `src_camera_observation.csv` |
| **ANPR Observation** | `observation_id` (`OBS0000001`…) | `gt_camera_observations.csv` & `src_camera_observation.csv` | 1 row / camera passage | N:1 to Camera, N:1 to Vehicle, grouped by `trip_id` (`trip_sequence = 1..4`) in GT | `observed_at` in `2026-10-20 06:00`..`2026-10-26 22:00`; `source_updated_at = observed_at + 0..180s` | `src_camera_observation.csv` → PostgreSQL → Publisher → Webhook → MongoDB/RAM |

---

## 4. Observed Cardinalities (`ARTIFACT-OBSERVED` — 50K Snapshot)

From the current CSVs in `output/` (`total_persons = 50,000`, `total_vehicles = 50,000`, `total_observations = 50,000`):

- **Persons:** `50,000` (100% unique `person_id` and `identity_document_number`).
- **BHXH:** `35,000` unique persons (`70.0%`) → `42,099` rows (`1.203` periods/person; confirms hardcoded `0.20` multi-period rate vs. declared `0.15`).
- **Telecom:** `25,000` unique customers (`50.0%`) → `32,432` subscription rows (`1.297` SIMs/customer, matching expected `0.75×1 + 0.20×2 + 0.05×3 = 1.30`).
- **Vehicle Registrations:** `12,500` unique owners (`25.0%`) → `50,000` vehicles (`4.00` vehicles/owner).
- **Camera Observations:** `20` cameras, `50,000` observations across `21,751` trips (`2.30` obs/trip) involving `17,784` distinct vehicles (`35.6%` of the 50K vehicle fleet).
- **BHXH ∩ Telecom (`gt_identity_matches.csv`):** `15,000` unique persons (`30.0%` of `N`) → `19,418` rows (`1.295` SIMs/person).
- **All three sources (`BHXH ∩ Telecom ∩ Vehicle`):** `3,750` unique persons (`30.0%` of `V = 12,500`).
