---
title: Column-Level Data Dictionary
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Data Dictionary

Complete column-level specification for all **4 operational source CSVs** (`output/sources/`) and **8 ground-truth CSVs** (`output/ground_truth/`), verified directly against `generator/notebooks/generate.ipynb` (`CODE-VERIFIED`) and the 50,000-scale CSV artifacts (`ARTIFACT-OBSERVED`). All example values are purely illustrative synthetic format patterns.

**Identifier Class Legend:** `PK` = Primary/Record Key, `CK` = Candidate Unique Key, `FK` = Logical Foreign Key, `CAN` = Canonical Internal GT ID (forbidden in operational sources), `ATTR` = Attribute, `OP` = Operational Metadata, `EVAL` = Evaluation Label.

---

## 1. Operational Source Datasets (`output/sources/`)

### 1.1 `src_social_insurance.csv` (26 Columns — Cell 14)

| Field | Logical Type | Format / Unit | Nullable | Class | Origin & Generation Logic |
|---|---|---|---|---|---|
| `insurance_start_date` | `date` | `YYYY-MM-DD` | No | `ATTR` | Random date ≥ `max(2010-01-01, dob + 18y)` (`bhxh_rng`); 1 or 2 periods/person |
| `medical_facility_code` | `string` | 5 digits (`PPNNN`) | No | `ATTR` | 2-digit new province code + 3-digit hospital index from `benh_vien_34_tinh_thanh.json` |
| `initial_care_facility` | `string` | UTF-8 text | No | `ATTR` | Hospital name matched to `residence_province` |
| `insurance_agency_name` | `string` | `Cơ quan BHXH <province>` | No | `ATTR` | Derived from `person["residence_province"]` |
| `full_name` | `string` | UTF-8 NFC | No | `ATTR` | Copied from `gt_person_master.full_name` |
| `date_of_birth` | `date` | `YYYY-MM-DD` | No | `ATTR` | Copied from `gt_person_master.date_of_birth` |
| `gender` | `string` | `Nam` \| `Nữ` | No | `ATTR` | Copied from `gt_person_master.gender` |
| `insurance_number` | `string` | 10 digits | No | `CK` (per person) | Unique per BHXH person; first 2 digits = `cccd[1:3]` + 8 random digits |
| `health_insurance_number` | `string` | 10 digits or 15 chars | No | `ATTR` | `>= 2021-04-01`: 10-digit `insurance_number`; `< 2021-04-01`: `[DN|CH|NN|HC|TK|QN|CA][4|5][prov2|97|98][10d]` |
| `ethnicity` | `string` | 54 VN ethnicities | No | `ATTR` | Copied from `gt_person_master.ethnicity` |
| `residence_commune` | `string` | New ward with type | No | `ATTR` | Copied from `gt_person_master.residence_commune` |
| `residence_province` | `string` | New 34-province name | No | `ATTR` | Copied from `gt_person_master.residence_province` |
| `residence_commune_old` | `string` | Old level-3 ward | No | `ATTR` | Pre-2025 commune via `administrative_crosswalk_old_new.json` |
| `residence_district_old` | `string` | Old level-2 district | No | `ATTR` | Pre-2025 district via crosswalk |
| `residence_province_old` | `string` | Old 63-province name | No | `ATTR` | Pre-2025 province via crosswalk |
| `residence_commune_new` | `string` | Post-2025 commune | No | `ATTR` | Post-2025 2-level commune |
| `residence_province_new` | `string` | Post-2025 province | No | `ATTR` | Post-2025 2-level province |
| `residence_address_old` | `string` | `Detail, Ward, Dist, Prov` | No | `ATTR` | Full 3-level historical formatted address (≥3 commas) |
| `residence_address_new` | `string` | `Detail, Ward, Prov` | No | `ATTR` | Full 2-level contemporary formatted address (≥2 commas) |
| `identity_document_number` | `string` | 12 digits | No | `FK` | Copied from `gt_person_master.identity_document_number` |
| `identity_document_type` | `string` | Constant `"CCCD"` | No | `ATTR` | Always `"CCCD"` |
| `nationality` | `string` | Constant `"Việt Nam"` | No | `ATTR` | Copied from `gt_person_master.nationality` |
| `insurance_salary` | `decimal` | VND (`0.01` precision) | No | `ATTR` | Hardcoded `randint(50, 300) * 100_000` (5M–30M VND; ignores `LOGIC_CONFIG` `ISS-003`) |
| `occupation` | `string` | BLS Vietnam title | No | `ATTR` | Copied from `gt_person_master.occupation` (mapped VNR500/police/military titles) |
| `employer_name` | `string` | UTF-8 text | No | `ATTR` | Selected by `pick_employer()` enforcing 5 domain rules (`employer_occupation_rules.json`) |
| `employer_tax_token` | `string` | 10 digits | No | `ATTR` | Tax identifier paired with `employer_name` |

### 1.2 `src_telecom_customers.csv` (32 Columns — Cell 12)

| Field | Logical Type | Format / Unit | Nullable | Class | Origin & Generation Logic |
|---|---|---|---|---|---|
| `msisdn` | `string` | 10 digits (`0...`) | No | `CK` | Unique; SIM 1 = `gt_person_master.phone_number`; SIM 2–3 sampled from `vietnam_mobile_prefixes.json` |
| `telco_operator` | `string` | 6 operators | No | `ATTR` | Mapped from `msisdn[:3]` (`Viettel`, `VinaPhone`, `MobiFone`, `Vietnamobile`, `Gmobile`, `MVNO`) |
| `identity_document_number` | `string` | 12 digits | No | `FK` | Copied from `gt_person_master` |
| `document_issue_date` | `date` | `YYYY-MM-DD` | No | `ATTR` | Copied from `gt_person_master` (`2021-01-01`..`2025-12-31`) |
| `document_issue_place` | `string` | 2 authorities | No | `ATTR` | `"Bộ Công an"` (`>= 2024-07-01`) or `"Cục Cảnh sát QLHC về TTXH"` (`< 2024-07-01`) |
| `document_expiry_date` | `date` | `YYYY-MM-DD` | **Yes** | `ATTR` | Null if issued at age ≥58; else milestone birthday (14/25/40/60) |
| `residence_address` | `string` | Full new address | No | `ATTR` | Equal to `residence_address_new` |
| `customer_id` | `string` | `C000001`… | No | `FK` | 1 per telecom person (`1..N_telecom`) |
| `full_name`, `date_of_birth`, `gender`, `nationality` | `string`/`date` | Same as Person Master | No | `ATTR` | Copied from `gt_person_master` |
| `contract_id` | `string` | `CONTRACT000001`… | No | `CK` | Sequential unique per subscription |
| `sub_id` | `string` | `SUB000001`… | No | `PK` | Sequential unique per subscription |
| `email` | `string` | `<given>.<fam><yy>@gmail.com` | No | `ATTR` | Copied from `gt_person_master.email` |
| `sim_serial` | `string` | 19 digits (`898401...`) | No | `CK` | Fixed prefix `"898401"` + 13-digit sequence (`ISS-010`) |
| `imsi` | `string` | 15 digits (`45204...`) | No | `CK` | Fixed prefix `"45204"` + 10-digit sequence (`ISS-010`) |
| `plan_code` | `string` | 6 plan codes | No | `ATTR` | `PRE_BASIC`/`PRE_DATA`/`PRE_COMBO` or `POST_BASIC`/`POST_DATA`/`POST_COMBO` (hardcoded `ISS-004`) |
| `sim_activated_at` | `datetime` | `DD-MM-YYYY HH:MM:SS` | No | `OP` | `telecom_active_start`..`as_of_date`, weighted daytime hour distribution (≥85% in 07:00–21:59) |
| `plan_type` | `string` | `Trả trước` \| `Trả sau` | No | `ATTR` | 50/50 random choice (hardcoded `ISS-004`) |
| `interests` | `string` | 1 of 165 hobbies | No | `ATTR` | One choice per customer from `hobbies.json` |
| `occupation` | `string` | BLS Vietnam title | No | `ATTR` | Copied from `gt_person_master.occupation` |
| `billing_address` | `string` | Full new address | No | `ATTR` | Equal to `residence_address_new` |
| `residence_commune`, `residence_province`, `residence_*_old` (3), `residence_*_new` (2), `residence_address_old`, `residence_address_new` | `string` | Same as BHXH/Person | No | `ATTR` | 9 address columns synced 100% with `gt_person_master` |

### 1.3 `src_vehicle_registrations.csv` (28 Columns — Cell 10)

| Field | Logical Type | Format / Unit | Nullable | Class | Origin & Generation Logic |
|---|---|---|---|---|---|
| `plate_number` | `string` | `^[0-9]{2}[A-Z]{1,2}[0-9]{5}$` | No | `PK` | Unique normalized plate: 2-digit province code + 1 letter (car) or 2 letters (moto) + 5 digits |
| `plate_color` | `string` | `Trắng` \| `Vàng` | No | `ATTR` | Moto: 100% `Trắng`; Car: `83% Trắng` / `17% Vàng` |
| `vehicle_color` | `string` | Vietnamese color | No | `ATTR` | From `vehicles.json` (`paint_color`) |
| `owner_document_number` | `string` | 12 digits | No | `FK` | Copied from `gt_person_master.identity_document_number` |
| `owner_document_issue_date` | `date` | `YYYY-MM-DD` | No | `ATTR` | Copied from `gt_person_master.document_issue_date` |
| `owner_document_issue_place` | `string` | 2 authorities | No | `ATTR` | Copied from `gt_person_master.document_issue_place` |
| `registered_owner_name`, `registered_owner_dob`, `registered_owner_gender` | `string`/`date` | Same as Person Master | No | `ATTR` | Copied from `gt_person_master` |
| `plate_registration_date` | `date` | `YYYY-MM-DD` | No | `ATTR` | Random date in `2026-01-01`..`2026-10-26` (hardcoded `ISS-005`) |
| `registration_fee_payment_place` | `string` | `Điểm thu lệ phí trước bạ - <prov>` | No | `ATTR` | Normalized `name_with_type` province |
| `owner_address` | `string` | Full new address | No | `ATTR` | Equal to `gt_person_master.residence_address_new` |
| `residence_commune_old` .. `residence_address_new` (7 cols) | `string` | Same as Person Master | No | `ATTR` | Dual old/new administrative address fields |
| `created_at` | `datetime` | `DD-MM-YYYY HH:MM:SS` | No | `OP` | Registration day `08:00–16:59` (`vehicle_created_rng`) if `updated_at > registered_at`, else `07:00:00` |
| `source_updated_at` | `datetime` | `DD-MM-YYYY HH:MM:SS` | No | `OP` | `registered_at`..`as_of` converted from UTC midnight → always `07:00:00` VN time |
| `contact_phone` | `string` | 10 digits | No | `ATTR` | Copied from `gt_person_master.phone_number` |
| `contact_email` | `string` | Email | No | `ATTR` | Copied from `gt_person_master.email` |
| `vehicle_type` | `string` | `Xe máy` \| `Ô tô` | No | `ATTR` | Controlled by `vehicle_motorcycle_rate` (`90%` / `10%`) |
| `manufacture_year` | `integer` | 4-digit year | No | `ATTR` | From `vehicles.json` |
| `vehicle_model` | `string` | Model string | No | `ATTR` | From `vehicles.json` (`model_name`) |
| `vin_token` | `string` | 17 alphanumeric chars | No | `CK` | Unique: 5-char template prefix + `"I"` + 11-digit vehicle sequence |
| `engine_token` | `string` | `<prefix>-NNNNNN` | No | `CK` | Unique: template engine prefix + 6-digit vehicle sequence |

### 1.4 `src_camera_observation.csv` (21 Columns — Cell 16)

| Field | Logical Type | Format / Unit | Nullable | Class | Origin & Generation Logic |
|---|---|---|---|---|---|
| `observation_id` | `string` | `OBS0000001`… | No | `PK` | Sequential after sorting by `(observed_at, trip_id, trip_sequence)` |
| `camera_id` | `string` | `CAM_<CITY>_<RD>_<NN>` | No | `FK` | From `camera_road_catalog.json` (20 cameras) |
| `location_code` | `string` | `LOC_CAM_0001`… | No | `ATTR` | Unique camera location code |
| `camera_name` | `string` | UTF-8 text | No | `ATTR` | Display name of camera |
| `road_name` | `string` | UTF-8 text | No | `ATTR` | Full road name (e.g., `Đường Phạm Văn Đồng`) |
| `province_name` | `string` | `Thành phố Hà Nội` \| `Thành phố Hồ Chí Minh` | No | `ATTR` | Camera city |
| `latitude`, `longitude` | `float` | WGS-84 degrees | No | `ATTR` | OSM polyline coordinates from `camera_road_catalog.json` |
| `observed_at` | `datetime` | `DD-MM-YYYY HH:MM:SS` | No | `OP` | Monotonically increasing along multi-camera trips (`distance / speed`) |
| `detected_plate_number` | `string` | `[A-Z0-9]+` | No | `FK` | Exact copy of `gt_plate_assignments.plate_number` (no OCR noise) |
| `detected_plate_color` | `string` | `Trắng` \| `Vàng` | No | `ATTR` | Exact copy of `gt_plate_assignments.plate_background` |
| `detected_vehicle_type` | `string` | `Xe máy` \| `Ô tô` | No | `ATTR` | Exact copy of `gt_vehicles.vehicle_type` |
| `confidence_score` | `float` | `0.920..0.990` (3 dec) | No | `OP` | Uniform random `[0.92, 0.99]` |
| `speed_kph` | `float` | `25.0..55.0` km/h (1 dec) | No | `OP` | Constant speed sampled per trip from `camera_speed_min/max_kph` |
| `lane_number` | `integer` | `1..lane_count` | No | `OP` | Random integer bounded by camera `lane_count` |
| `image_snapshot_path` | `string` | `synthetic://camera-ai/YYYY/MM/DD/<cam>/<obs>/frame.jpg` | No | `OP` | Unique synthetic URI (no real image file) |
| `observation_direction` | `string` | Compass arrow (e.g. `Bắc → Nam`) | No | `ATTR` | From camera catalog |
| `camera_location_address` | `string` | `<road>, <province>` | No | `ATTR` | From camera catalog |
| `camera_managing_agency` | `string` | Police traffic agency name | No | `ATTR` | Hanoi or HCMC traffic police agency |
| `source_updated_at` | `datetime` | `DD-MM-YYYY HH:MM:SS` | No | `OP` | `observed_at + randint(0, 180)s`; keyset cursor for `camera_publisher` |
| `plate_crop_image_path` | `string` | `synthetic://camera-ai/.../plate_crop.jpg` | No | `OP` | Unique synthetic URI |

---

## 2. Ground Truth Datasets (`output/ground_truth/`)

### 2.1 `gt_person_master.csv` (40 Columns — Cell 05)
- **Canonical keys & identity:** `person_id` (`PK`, `CAN`), `identity_document_number` (`CK`, 12d), `national_id` (identical duplicate of `identity_document_number`).
- **Demographics & contact:** `full_name`, `gender`, `date_of_birth` (`YYYY-MM-DD`), `ethnicity`, `nationality` (`"Việt Nam"`), `phone_number` (`CK`, 10d), `email` (`CK`, `@gmail.com`), `occupation` (BLS title; BHXH members draw from `mapped_job_titles`, non-BHXH from `unmapped_job_titles`).
- **Identity card metadata:** `document_issue_date`, `document_issue_place`, `document_expiry_date` (**nullable** at age ≥58).
- **Geography (coupled to residence — see `ISS-007`):** `place_of_origin_code` (3d), `place_of_origin_province`, `birth_province`, `birth_province_code` (3d), `residence_province`, `residence_commune`, `permanent_province`, `permanent_commune`, `native_province`, `native_commune`.
- **Dual old/new addresses (7 cols):** `residence_commune_old`, `residence_district_old`, `residence_province_old`, `residence_commune_new`, `residence_province_new`, `residence_address_old`, `residence_address_new`.
- **OSM street metadata (nullable on 167 fallback wards):** `residence_street_name`, `residence_house_number`, `residence_location_id`, `residence_latitude`, `residence_longitude`, plus non-null status flags `residence_detail_source` (`osm`|`synthetic`|`fallback_admin`), `street_match_status` (`matched`|`fallback`), `old_address_match_status` (`crosswalk_unique`|`synthetic_candidate_selected`|`unresolved`).
- **Audit timestamp:** `created_at` (`DD-MM-YYYY HH:MM:SS` from wall-clock `datetime.now()` — nondeterministic, `ISS-006`).

### 2.2 `gt_source_membership.csv` (4 Columns — Cell 05)
`person_id` (`PK`, `CAN`), `has_bhxh` (`bool`), `has_telecom` (`bool`), `has_vehicle_registration` (`bool`).

### 2.3 `gt_vehicles.csv` (8 Columns — Cell 10)
`vehicle_id` (`PK`, `CAN`), `vehicle_type`, `vehicle_brand`, `vehicle_model`, `manufacture_year` (`int`), `vehicle_color`, `vin_token` (`CK`, 17ch), `engine_token` (`CK`).

### 2.4 `gt_vehicle_registrations.csv` (6 Columns — Cell 10)
`vehicle_registration_id` (`PK`, `CAN`), `vehicle_id` (`FK`, `CAN`), `registered_owner_person_id` (`FK`, `CAN`), `registration_province`, `valid_from` (`DD-MM-YYYY 00:00:00`), `valid_to` (**100% null**).

### 2.5 `gt_plate_assignments.csv` (9 Columns — Cell 10)
`plate_assignment_id` (`PK`, `CAN`), `vehicle_id` (`FK`, `CAN`), `plate_number` (`CK`), `plate_code` (2d), `plate_series` (1–2 letters), `plate_background` (`Trắng`|`Vàng`), `plate_text_color` (`"Đen"`), `valid_from` (`DD-MM-YYYY 00:00:00`), `valid_to` (**100% null**).

### 2.6 `gt_cameras.csv` (24 Columns — Cell 16)
`camera_id` (`PK`), `location_code` (`CK`), `camera_name`, `road_segment_id`, `osm_way_id`, `road_name`, `canonical_road_name`, `province_name`, `city_key` (`hanoi`|`ho_chi_minh`), `latitude`, `longitude`, `bearing_deg`, `observation_direction`, `direction_code`, `route_position_m` (`float`, meters), `lane_count` (`int`), `monitored_lanes`, `camera_type`, `resolution`, `fps` (`30`), `installation_date` (`YYYY-MM-DD`), `status` (`ACTIVE`), `camera_location_address`, `camera_managing_agency`.

### 2.7 `gt_camera_observations.csv` (26 Columns — Cell 16)
All source observation identifiers/measurements plus canonical linkage and trip labels: `observation_id` (`PK`), `camera_id`, `location_code`, `observed_at`, `vehicle_id` (`CAN`), `registered_owner_person_id` (`CAN`), `detected_plate_number`, `detected_plate_color`, `detected_vehicle_type`, `vehicle_brand`, `vehicle_model`, `vehicle_color`, `confidence_score`, `speed_kph`, `lane_number`, `image_snapshot_path`, `province_name`, `road_name`, `trip_id` (`CAN`, `TRIP0000001`…), `trip_sequence` (`1..4`), `is_local_vehicle` (`bool`), `route_position_m` (`float`), `camera_location_address`, `camera_managing_agency`, `source_updated_at`, `plate_crop_image_path`.

### 2.8 `gt_identity_matches.csv` (14 Columns — Cell 18)
`person_id` (`CAN`), `identity_document_number`, `full_name`, `date_of_birth`, `gender`, `customer_id`, `sub_id`, `msisdn`, `telco_operator`, `sim_order` (`SIM_1`, `SIM_2`, `SIM_3`), `insurance_number`, `employer_name` (from first BHXH row only), `residence_province`, `match_type` (`EVAL`, constant `"EXACT_GROUND_TRUTH_MATCH"`).
