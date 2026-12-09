---
title: Reproducibility and Deterministic Generation
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Reproducibility & Deterministic Generation

Documents how randomness, seeding, state dependencies, and nondeterministic sources currently behave in `generator/notebooks/generate.ipynb` (`CODE-VERIFIED`).

> **Current Guarantee:** This generator is **nearly deterministic**, **NOT** byte-for-byte reproducible today, because `gt_person_master.created_at` reads the live system wall clock (`datetime.now()`, `ISS-006`). All other data columns are deterministic under identical code, `CONFIG`, reference files, Python version, and top-to-bottom notebook execution.

---

## 1. Seed Architecture & RNG Stream Map (`CODE-VERIFIED`)

Master seed: `SYSTEM_CONFIG["seed"] = 42` (Cell 01 L152). Every stage creates an isolated `random.Random` instance using fixed integer offsets—no global `random.*` or `numpy.random` calls are used in generation:

| RNG Variable | Initialization | Cell | Purpose / Consuming Logic |
|---|---|---|---|
| `rng` | `random.Random(CONFIG["seed"])` | Cell 01 L178 | **Unused** after initialization |
| `person_rng` | `random.Random(CONFIG["seed"] + 3)` | Cell 05 L7 | Gender, names, DOB, ward, CCCD, ethnicity, primary phone, occupation, CCCD issue date |
| `rng` (local) | `random.Random(CONFIG["seed"] + 4)` | Cell 05 L130/252 | `allocate_source_membership_venn()` — shuffles `all_pids_list` into 8 disjoint Venn regions |
| `addr_rng` | `random.Random(CONFIG["seed"] + 2025)` | Cell 05 L8 | Picks 1 pre-2025 candidate address when a new ward maps to multiple old wards |
| `address_rng` | `random.Random(CONFIG["seed"] + 17)` | Cell 05 L9 | Picks OSM street candidate, synthetic house number (`1–299` + optional `A/B/C`), or fallback `Tổ dân phố`/`Thôn` |
| `vehicle_rng` | `random.Random(CONFIG["seed"] + 5)` | Cell 10 L12 | Shuffles owners/types/plate colors, dead `issue_dates` loop, picks vehicle model, plate code/series/digits, registration & update dates |
| `vehicle_created_rng` | `random.Random(CONFIG["seed"] + 31)` | Cell 10 L13 | Generates `created_at` office-hour time (`08:00–16:59`) independently of `vehicle_rng` |
| `telecom_rng` | `random.Random(CONFIG["seed"] + 6)` | Cell 12 L5 | Customer interests, SIM count (1–3), extra MSISDNs, plan type/code, SIM activation date & weighted hour |
| `bhxh_rng` | `random.Random(CONFIG["seed"] + 7)` | Cell 14 L10 | 10-digit `insurance_number`, initial care hospital, 2-period coin flip, start/end dates, `pick_employer()`, BHYT object code, salary |
| `cam_rng` | `random.Random(CONFIG["seed"] + 11)` | Cell 16 L17 | Time slot sampling, corridor/camera selection, trip speed, O(1) vehicle draws, confidence score, lane number, update delay (`0–180s`) |

---

## 2. Hidden RNG Coupling & Fragile State (`CODE-VERIFIED`)

1. **`_dummy_seed_keeper` (Cell 05 L299):** Explicitly consumes one `person_rng.randint(1, 30)` call per person to preserve legacy `person_rng` stream alignment for CCCD/phone/email after earlier address logic moved to `address_rng`. Removing it shifts every downstream person attribute.
2. **Dead-code `issue_dates` loop (Cell 10 L124–131):** Calls `vehicle_rng.randint(...)` once per `owner_id` to populate `issue_dates`, which is **never used** (line 361 reads `owner["document_issue_date"]`). Removing this dead code shifts every generated vehicle model, plate, and date (`ISS-005`).
3. **Reference file ordering sensitivity:** `wards.values()`, `street_by_ward[ward_code]`, `vehicles.json`, `employer_occupation_rules.json`, and `boy.txt`/`girl.txt` are indexed by position via `rng.choice()`. Any reordering or addition in `generator/data/reference/` alters generated records even with the same seed.
4. **Python version sensitivity:** `random.Random` Mersenne Twister output and `dict`/set iteration order can vary across major Python releases.

---

## 3. Confirmed Nondeterminism Sources (`CODE-VERIFIED`)

| Source | Location | Impact | Fix Strategy (`PROPOSED`) |
|---|---|---|---|
| `datetime.now(timezone(timedelta(hours=7)))` | `generate.ipynb` Cell 05 L503 (`gt_person_master.created_at`) | Every execution produces different `created_at` timestamps in `gt_person_master.csv` | Derive `created_at` deterministically from `CONFIG["as_of_date"]` (or fixed run timestamp in `CONFIG`) |
| `set` iteration order in `allocate_source_membership_venn` | Cell 05 L230–239 | `gt_source_membership` iterates `person_ids` (ordered list), so safe; however, any future code iterating `bhxh_ids`/`telecom_ids`/`owner_ids` sets directly without `sorted()` would be nondeterministic across `PYTHONHASHSEED` runs | Always iterate `sorted(...)` or DataFrame column order (already done in Cells 10, 12, 14) |
| Out-of-order notebook cell re-execution | Jupyter interactive state | Re-running Cell 10/12/14/16 without resetting earlier cells can mismatch DataFrames or mutate globals | Always run **Restart Kernel & Run All Cells** |

---

## 4. Reproducing a Dataset Today

To reproduce a run (identical across all columns except `gt_person_master.created_at`):
1. Check out the exact Git commit (e.g., `fad9168`) and ensure `generator/data/reference/` files are unmodified.
2. Use the same Python minor version (3.13) and matching `pandas`/`numpy` versions.
3. Keep `USER_CONFIG`, `DEFAULT_CONFIG`, `LOGIC_CONFIG`, and `SYSTEM_CONFIG` identical (especially `seed`).
4. Execute `generator/notebooks/generate.ipynb` from a **fresh kernel**, Cells 01 → 20 in order.

---

## 5. Recommended Reproducibility Improvements (`PROPOSED`)

- Emit an `output/run_manifest.json` on every export recording: `git_commit`, `python_version`, `pandas_version`, full resolved `CONFIG`, SHA-256 hashes of all consumed reference files, and row counts + SHA-256 checksums of all 12 exported CSVs.
- Eliminate `datetime.now()` from `gt_person_master.created_at` (`ISS-006`).
- Add an automated two-run determinism test comparing SHA-256 hashes of every exported CSV.
