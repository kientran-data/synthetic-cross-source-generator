---
title: Reference Data Catalogue Inventory
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Reference Data Inventory

Complete audit of all **19 files** under `generator/data/reference/` (`CODE-VERIFIED` and `ARTIFACT-OBSERVED`, ~51.1 MB total; 16 actively loaded at runtime, 3 unused). These are public/compiled domain lookup catalogues—**not** individual-level citizen records.

---

## 1. Master Inventory Table

| # | Relative Path (under `generator/data/reference/`) | Domain | Format & Size | Record Count | Consumed By | Provenance / Version | Known Limitations |
|---:|---|---|---|---:|---|---|---|
| 1 | `addresses/processed/street_candidates_by_ward.json` | OSM Streets by Ward | JSON dict (41.74 MB) | 3,154 wards (keyed by 5-digit new ward code) | `generate.ipynb` Cell 03 & 05 | Preprocessed from OpenStreetMap (no embedded metadata) | Covers 3,154 of 3,321 wards; remaining 167 wards trigger `fallback_admin` (`Tổ dân phố`/`Thôn`). Preprocessing scripts were removed in `e7be6ee`. |
| 2 | `camera_ai/camera_managing_agencies.json` | Traffic Police Agencies | JSON dict (226 B) | 2 (`hanoi`, `ho_chi_minh`) | **UNUSED** (`ISS-019`) | Unknown (manual JSON) | Never loaded by `generate.ipynb`; Cell 16 reads agency from `camera_road_catalog.json` or inline fallback strings. |
| 3 | `ethnicities/vietnam_ethnicities_reference.json` | 54 Ethnic Groups | JSON `{items: [...]}` (8.16 KB) | 54 ethnicities (`code`, `name`, `type`, `percentage`) | Cell 03 & 05 | Unknown (no embedded source/census year; Kinh = `85.32%`) | Several minority groups use string `"<0.01%"`; Cell 05 distributes remaining weight evenly across them. |
| 4 | `hobbies/hobbies.json` | Consumer Interests | JSON list (4.30 KB) | 165 strings | Cell 01 & 12 | Unknown (manual Vietnamese list) | Cleaned/deduplicated at load time in Cell 01. |
| 5 | `hospitals/benh_vien_34_tinh_thanh.json` | BHYT Hospitals (34 prov.) | JSON dict (124.9 KB) | 120 hospitals across 34 provinces | Cell 03 & 14 | Created `2026-10-27`; filtered from 222 source facilities | **Explicit embedded warning:** NOT an officially verified 2026 BHYT contract list (`108/120` entries marked unverified candidates). |
| 6 | `jobs/bls_jobs_vietnam.json` | Occupations | JSON list (83.2 KB) | 291 jobs (`title`, `url`, `category`, `slug`, `employment_domain`) | Cell 03, 05, 14 | Vietnam-localized BLS Occupational Outlook Handbook | No license/version header embedded. |
| 7 | `jobs/company_occupation_mapping.json` | Legacy Company–Job Map | JSON dict (135.6 KB) | 12 companies, 124 unique occupations | **UNUSED** (`ISS-019`) | Synthetic BHXH prototype metadata (`bls_occupation_total: 328`) | Superseded by `employer_occupation_rules.json`; never loaded by `generate.ipynb`. |
| 8 | `jobs/employer_occupation_rules.json` | Employer–Job Rules | JSON dict (713.2 KB) | 742 employers (`705` civilian, `20` military, `17` police) + 21 common, 8 police, 7 military support slugs | Cell 03 & 14 (`pick_employer`) | `"VNR500 2025 + BLS Occupational Outlook Handbook (Vietnam localized)"` | Tax tokens are synthetic/unverified per upstream metadata notes; no employer province mapping. |
| 9 | `jobs/VNR500_2025_theo_71_nganh_nghe.json` | VNR500 Raw Source | JSON dict (199.1 KB) | 742 companies across 74 industries (`year: 2025`) | **UNUSED** (`ISS-019`) | `vnr500.vn` 2025 (5 user-supplied lists) | Upstream reference file for `employer_occupation_rules.json`; not loaded directly by `generate.ipynb`. |
| 10 | `names/boy.txt` | Male Given/Middle Names | UTF-8 text (16.5 KB) | 1,236 lines | Cell 03 & 05 | Unknown (no provenance header) | Deduplicated & NFC-normalized at load time. |
| 11 | `names/girl.txt` | Female Given/Middle Names | UTF-8 text (16.8 KB) | 1,316 lines | Cell 03 & 05 | Unknown (no provenance header) | Deduplicated & NFC-normalized at load time. |
| 12 | `phone/vietnam_mobile_prefixes.json` | Mobile Prefixes & Share | JSON dict (2.04 KB) | 6 operators, 36 prefixes (10-digit post-2018 standard) | Cell 03, 05, 12, 18 | Post-2018 10-digit VN standard + ITU-T E.164 (no official source URL) | Market-share weights (`0.45, 0.30, 0.20, 0.03, 0.01, 0.01`) are synthetic approximations. |
| 13 | `place_of_origin/administrative_crosswalk_old_new.json` | Old 3-Level ↔ New 2-Level Crosswalk | JSON dict (6.87 MB) | 10,618 source rows; 63 old → 34 new provinces; 3,321 new wards | Cell 03 & 05 | `xa-cu-moi.csv` (SHA-256 recorded in metadata) | **Embedded caveats:** Third-party CSV, not legally verified; no machine-readable effective dates; 463 old wards map 1-to-many; 6 special/island areas lack complete historical codes; 3 province names normalized (`22`, `24`, `75`). |
| 14 | `place_of_origin/province.json` | 34 New Provinces | JSON dict (6.09 KB) | 34 provinces (`code`, `name`, `slug`, `type`, `name_with_type`) | Cell 03, 05, 10 | Post-2025 34-province structure (VietMap-style codes `11`–`96`; no source URL) | Province codes differ from historical 63-province CCCD codes (`tinh_tp.json`). |
| 15 | `place_of_origin/ward.json` | 3,321 New Wards/Communes | JSON dict (1.07 MB) | 3,321 wards (`code`, `parent_code`, `name`, `type`, `name_with_type`, `path_with_type`) | Cell 03, 05, 10 | Post-2025 2-level structure (no source URL) | Linked to `province.json` via `parent_code` and to crosswalk via normalized `(ward_name, province_name)`. |
| 16 | `province_code/tinh_tp.json` | 63 Historical Province Codes | JSON dict (11.3 KB) | 63 provinces (`code` `01`–`96`) | Cell 03 & 05 | Historical 63-unit Vietnamese province codes (no source URL) | Used to derive 3-digit CCCD prefix (`zfill(3)`). |
| 17 | `road_localtion/processed/camera_road_catalog.json` *(note path typo!)* | Camera AI Road Catalog | JSON dict (23.4 KB) | 4 roads × 5 cameras = 20 cameras | Cell 16 | `version: 2.0.0-geometry-baseline`, OSM `vietnam-261027.osm.pbf` | **Embedded caveat:** `oneway_turn_restriction_verified: False` (geometric continuity only; traffic direction/turn restrictions unverified). |
| 18 | `vehicle_types/vehicles.json` | Vehicle Models | JSON `{vehicle_inventory: [...]}` (64.0 KB) | 214 models (`127` cars, `87` motorcycles) | Cell 10 | Unknown (synthetic/curated templates) | Template `vin_number` & `engine_number` prefixes are used to fabricate unique `vin_token` & `engine_token`. |
| 19 | `vehicle_types/vietnam_license_plates.json` | Plate Codes by Province | JSON `{vietnam_license_plates: [...]}` (6.29 KB) | 34 provinces, 80 two-digit plate codes | Cell 10 | Post-2025 34-province plate code consolidation (no official citation) | Covers all 34 new provinces so merged provinces carry multiple 2-digit codes (e.g., An Giang: `["68", "67"]`). |

---

## 2. Update & Validation Procedure

1. **Before updating any reference file:** Understand that adding, removing, or reordering entries changes `rng.choice()` picks and breaks seed-based reproducibility (`REPRODUCIBILITY.md`).
2. **Preserve schemas & UTF-8 encoding:** Keep exact JSON keys consumed by Cells 01, 03, 05, 10, 14, and 16.
3. **Preserve path spelling:** Do **not** rename `road_localtion/` unless updating `generate.ipynb` Cell 16 L53 in the same change.
4. **Validation after update:** Run `generate.ipynb` end-to-end on a clean kernel and verify Cell 03 summary counts, Cell 05 ethnicity/CCCD assertions, Cell 10 province plate-code completeness check, Cell 14 5-rule employer assertions, and Cell 16 road/camera catalog assertions.
5. **Provenance hygiene:** Never add real citizen records; document source URL, date, and license whenever updating or adding a catalogue.
