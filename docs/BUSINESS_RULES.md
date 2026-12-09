---
title: Domain Business Rules and Invariants
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Domain Business Rules & Invariants

Catalog of Vietnamese domain rules implemented in `generator/notebooks/generate.ipynb` and `services/*/main.py` (`CODE-VERIFIED`). Each rule explicitly distinguishes **external regulatory/reference basis**, **project modeling assumptions**, and **known discrepancies or unverified legal claims**.

> **Compliance Disclaimer:** External legal compliance has **not** been independently audited by legal counsel. Rules citing Vietnamese statutes reflect the generator's modeling approximations and are marked as requiring authoritative verification where appropriate.

---

## 1. Person Identity & Demographics (Cell 05)

| Rule ID | Domain | Implemented Rule (`CODE-VERIFIED`) | Location | Nature & Verification Status | Known Exceptions / Limitations |
|---|---|---|---|---|---|
| **BR-01** | Vietnamese Names | `full_name = "<surname> <middle_and_given>"` using 16 common Vietnamese surnames + gender-matched names (`boy.txt`: 1,236; `girl.txt`: 1,316), UTF-8 NFC normalized (`Ð → Đ`). | Cell 03 L13–23, Cell 05 L12–16, L275–279 | Modeling assumption (`CODE-VERIFIED`) | Uniform distribution across 16 surnames (does not reflect real Vietnamese surname skew where `Nguyễn` ≈ 30–40%). |
| **BR-02** | CCCD 12-Digit Structure | `[prov_3][century_gender_1][yy_2][rand_6]`: `century_gender` = `0`/`1` (M/F, 1900–1999) or `2`/`3` (M/F, 2000–2099). Globally unique. | Cell 05 L287–290, L399–408 | Reference standard + **modeling simplification** (`CODE-VERIFIED`) | **Discrepancy (`ISS-007`):** Real Vietnamese CCCD digits 1–3 encode **registered place of birth**, not current residence. The generator sets `hist_code = prov_name_to_cccd_code[residence_province]` and forces `birth_province = permanent_province = native_province = residence_province`. Also falls back to `"01"` if a province name does not match `tinh_tp.json` (except explicit `"hue" → "46"`). |
| **BR-03** | Identity Card Issue Authority | Issue date uniform in `2021-01-01`..`2025-12-31` (hardcoded `ISS-002`). Dates `< 2024-07-01` → `"Cục Cảnh sát QLHC về TTXH"`; dates `>= 2024-07-01` → `"Bộ Công an"` (Law on Identification 2023 effective date). | Cell 05 L453–460 | Regulatory model (**requires external legal verification**) | Ignores `CONFIG["cccd_issue_start/end"]`; does not check `issue_date >= dob + 14y` explicitly (satisfied only because `dob <= 2005-12-31` and `issue >= 2021-01-01` → age ≥15). |
| **BR-04** | Identity Card Expiry | `calculate_cccd_expiry(dob, issue_date)`: age at issue `<12 → 14`, `<23 → 25`, `<38 → 40`, `<58 → 60`, `>=58 → None` (lifetime; 29 Feb maps to 28 Feb in non-leap years). | Cell 05 L88–115 | Regulatory model (Art. 21 Law on Identification 2023 — **requires external verification**) | `document_expiry_date` is intentionally nullable (~27.7% null in 50K snapshot). |
| **BR-05** | Ethnicity Distribution | Weighted sampling across 54 ethnicities from `vietnam_ethnicities_reference.json` (`Kinh` = `85.32%`); Cell 05 asserts `0.83 <= kinh_ratio <= 0.87`. | Cell 05 L49–67, L413–417, L551–552 | Reference-driven (`CODE-VERIFIED`) | Ignores `CONFIG["kinh_ethnicity_prob"]` (`ISS-002`). |
| **BR-06** | Dual 2025 Administrative Geography | Each person picks 1 of 3,321 post-2025 wards (`ward.json` across 34 new provinces), attaches pre-2025 3-level address via `administrative_crosswalk_old_new.json` (63 old provinces), and attaches OSM street + house number from `street_candidates_by_ward.json` (fallback `Tổ dân phố`/`Thôn 1–30` for 167 wards without OSM streets). | Cell 03 L50–91, Cell 05 L293–395 | Reference-driven (`CODE-VERIFIED`) | Crosswalk metadata explicitly warns it lacks machine-readable legal effective dates and has 463 split old wards + 6 incomplete island/special zones (`REFERENCE_DATA.md`). |
| **BR-07** | Mobile Phone & Email | 10-digit domestic VN mobile (`0` + 2-digit prefix + 7 random digits `1000000..9999999`) weighted by operator market share (6 operators, 36 prefixes). Unique globally. Email = `<given>.<family><yy>[_N]@gmail.com`. | Cell 05 L420–444 | Reference-driven + modeling assumption | Uses real `@gmail.com` domain and valid VN mobile prefixes (`SECURITY_PRIVACY.md` contactability risk). |

---

## 2. Telecom Rules (Cell 12)

| Rule ID | Domain | Implemented Rule (`CODE-VERIFIED`) | Location | Verification & Limitations |
|---|---|---|---|---|
| **BR-08** | SIM Multiplicity | Each `has_telecom` person gets 1 `customer_id` and `1` (75%), `2` (20%), or `3` (5%) subscriptions. SIM 1 reuses `gt_person_master.phone_number`; SIM 2–3 draw unique extra MSISDNs. | Cell 12 L58–85 | `CODE-VERIFIED` (`telecom_sim_choices/weights` active). |
| **BR-09** | SIM Serial (ICCID) & IMSI | `sim_serial = f"898401{sub_counter:013d}"` (19 digits); `imsi = f"45204{sub_counter:010d}"` (15 digits). | Cell 12 L88–89 | **Limitation (`ISS-010`):** Uses Viettel's MNC `45204` and single issuer `898401` for **all** operators regardless of `telco_operator`. |
| **BR-10** | SIM Activation Time | Date in `[telecom_active_start, as_of_date]`; hour sampled from 24-hour weighted profile with ≥85% in `07:00–21:59`. Formatted `DD-MM-YYYY HH:MM:SS`. | Cell 12 L105–121, L248–256 | `CODE-VERIFIED`. Does not constrain `sim_activated_at >= document_issue_date`. |

---

## 3. Social & Health Insurance — BHXH / BHYT (Cell 14)

| Rule ID | Domain | Implemented Rule (`CODE-VERIFIED`) | Location | Verification & Limitations |
|---|---|---|---|---|
| **BR-11** | BHXH Number (10-digit) | Unique 10-digit string per BHXH participant: `cccd[1:3] + rand_8`. Same `insurance_number` across all periods of a person. | Cell 14 L145–163, L386–390 | Modeling approximation (`CODE-VERIFIED`). Because `cccd[:3]` mirrors `residence_province`, BHXH prefix mirrors residence. |
| **BR-12** | BHYT Card Number (Time-Aware) | For `insurance_start_date >= 2021-04-01`: 10-digit `insurance_number` (citing Decision 1666/QĐ-BHXH). For `< 2021-04-01`: 15-char `[obj_2][benefit_1][prov_2][insurance_number_10]` (citing Decision 1351/QĐ-BHXH), where Military = `QN597`, Police = `CA598`, Hospitals = `CH`/`DN` (85/15) + `4`, FDI/LLC = `DN`/`NN` (85/15) + `4`, others = `DN`/`NN`/`HC`/`TK` (85/5/5/5) + `4`. | Cell 14 L252–287, L393–417 | Regulatory model (**requires external verification**). Keyword matching on `employer_name.upper()` (`"QUÂN SỰ"`, `"CÔNG AN"`, `"BỆNH VIỆN"`, etc.). |
| **BR-13** | Employment Periods & Non-Overlap | `earliest_start = max(2010-01-01, dob + 18y)`. 20% probability (hardcoded `ISS-001`, ignoring `CONFIG["bhxh_multi_period_rate"]=0.15`) of 2 periods if `as_of - earliest_start >= 730d`. Period 1: `first_start`..`first_end` (≥180d); gap ≥30d before `second_start`. `gt_insurance_records` uses half-open `[valid_from, valid_to)` (`valid_to = end + 1 day` or `NaT`), asserting `prev.valid_to <= curr.valid_from`. | Cell 14 L171–239, L294–315, L490–495 | `CODE-VERIFIED`. Single-period upper bound hardcodes `date(2026, 6, 1)`. `insurance_end_date` is omitted from `src_social_insurance.csv`. |
| **BR-14** | 5-Rule Employer–Occupation Compatibility | `pick_employer()`: (1) Police core slugs → ONLY `police_employers` (17); (2) Military core slugs → ONLY `military_employers` (20); (3) Civilian occupations → ONLY `civilian_employers` (705); (4) Support slugs → civilian by default (80/20 core/support), 5% police/military only if in explicit allowlist (`police_support_slugs` / `military_support_slugs`); (5) Fallback restricted to `civilian_employers`. Prefers different employer for period 2. | Cell 14 L27–85, L444–474 | `CODE-VERIFIED` and asserted row-by-row. **Modeling assumption:** Employer geography is NOT tied to employee `residence_province` (e.g., an An Giang police unit can employ a Gia Lai resident). |
| **BR-15** | Healthcare Facility & Agency Alignment | `initial_care_facility` and `insurance_agency_name` (`Cơ quan BHXH <residence_province>`) are strictly matched to the person's `residence_province` using `benh_vien_34_tinh_thanh.json`. | Cell 14 L183–184, L319, L420–427 | Modeling assumption (`CODE-VERIFIED`). Real-world workers sometimes register BHYT facilities near their workplace province rather than residence. Hospital file explicitly warns 108/120 entries are unverified BHYT candidates. |
| **BR-16** | Insurance Salary | Uniform integer multiple of 100,000 VND between 5,000,000 and 30,000,000 VND (`Decimal("0.01")`). | Cell 14 L284–286 | `CODE-VERIFIED`, ignores `CONFIG["bhxh_salary_*"]` (`ISS-003`). Not correlated with occupation or statutory minimum/cap wages. |

---

## 4. Vehicle Registration & License Plates (Cell 10)

| Rule ID | Domain | Implemented Rule (`CODE-VERIFIED`) | Location | Verification & Limitations |
|---|---|---|---|---|
| **BR-17** | Owner-to-Vehicle Allocation | Every `has_vehicle_registration=True` person receives ≥1 vehicle; remaining `total_vehicles - V` vehicles are assigned uniformly at random among `owner_ids`. | Cell 10 L112–116 | `CODE-VERIFIED`. |
| **BR-18** | Vehicle Type & Plate Color | Exact rounded split: `90% Xe máy` (100% white plate `Trắng`), `10% Ô tô` (`83% Trắng`, `17% Vàng`), text color always `Đen`. | Cell 10 L153–179, L247–251 | `CODE-VERIFIED`. Does not model blue (government) or red (military) plates. |
| **BR-19** | Normalized License Plate | `[plate_code_2d][series][5d]` with no `-`, `.`, or spaces (`^[0-9]{2}[A-Z0-9]+$`). `plate_code` comes from `vietnam_license_plates.json` matched to owner's `residence_province`. Car series = 1 letter; motorcycle series = 2 letters from `"ABCDEFGHKLMNPSTUVXYZ"`. Globally unique. | Cell 10 L183, L220–244, L454–457 | `CODE-VERIFIED`. Real Vietnamese 2-wheel plates also include letter+digit series (e.g., `B1`), not modeled here. |
| **BR-20** | VIN & Engine Tokens | `vin_token = f"{vin_prefix_5}I{i:011d}"` (17 chars, unique); `engine_token = f"{engine_prefix}-{i:06d}"` (unique). | Cell 10 L207–217, L450–452 | Synthetic token pattern (`CODE-VERIFIED`); uses `"I"` in position 6 (note: real ISO 3779 VINs forbid letters `I`, `O`, `Q`). |
| **BR-21** | Registration Temporal Order | `2026-01-01 <= plate_registration_date <= created_at <= source_updated_at <= 2026-10-26`. `created_at` is `08:00–16:59` on registration day when `updated_at > registered_at`, else equals `source_updated_at` (`07:00:00`). | Cell 10 L184–185, L254–296, L427–429 | `CODE-VERIFIED`. Hardcodes `as_of` and `registration_start` (`ISS-005`). Does not check `manufacture_year <= registered_at.year` or `dob + 18y <= registered_at`. |

---

## 5. Camera AI & ANPR Observations (Cell 16)

| Rule ID | Domain | Implemented Rule (`CODE-VERIFIED`) | Location | Verification & Limitations |
|---|---|---|---|---|
| **BR-22** | Road Corridors & Camera Placement | 20 active cameras (5 per road × 4 roads across Hanoi & HCMC) loaded strictly from `camera_road_catalog.json` with monotonically ordered `route_position_m`. | Cell 16 L53–157 | `CODE-VERIFIED`. Catalog metadata notes `oneway_turn_restriction_verified: False` (geometric continuity only). |
| **BR-23** | Trip Physics & Cooldown | Trips span 1 camera or `2..4` consecutive corridor cameras (65% multi-camera rate) at constant speed `25–55 km/h`; travel time = `round(delta_m / speed_mps)`. Vehicle must satisfy `valid_for_trip()` (`reg_valid_from <= start_time` and `end_time < valid_to`), same-city cooldown `>= 10 min`, and intercity cooldown `>= 12 hours`. | Cell 16 L184–319 | `CODE-VERIFIED` and verified by vectorized checks (L452–500). Uniformly selects from all 50K vehicles nationwide (not weighted toward Hanoi/HCMC local plates; `is_local_vehicle` is computed *ex post*). |
| **BR-24** | Observation Timestamps & Integrity | `observed_at` in `[2026-10-20 06:00, 2026-10-26 22:00]`; `source_updated_at = observed_at + randint(0, 180)s`; `lane_number` in `1..camera.lane_count`; `detected_plate_number` copied cleanly from `gt_plate_assignments`. | Cell 16 L326–399, L436–522 | `CODE-VERIFIED`. Zero OCR noise (`confidence_score` always `0.920..0.990`). |
