---
title: Coding Standards and Engineering Conventions
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Coding Standards

This document separates **observed existing conventions** (`CODE-VERIFIED`) from **recommended future standards** (`PROPOSED`). No linter, formatter (`ruff`, `black`, `flake8`), or type checker (`mypy`) is currently configured in this repository.

---

## 1. Runtime & Python Compatibility (`CODE-VERIFIED`)

- **Container Python version:** `python:3.13-slim` across all 4 service `Dockerfile`s.
- **Type annotation syntax:** Modern Python 3.10+ union syntax (`str | None = None`) is used in all 4 services (`services/*/main.py`).
- **Notebook Python:** Compatible with Python 3.11+ (uses `zoneinfo.ZoneInfo`, `pathlib.Path`, `datetime.fromisoformat`, f-strings).

---

## 2. Observed Existing Conventions (`CODE-VERIFIED`)

### File & Module Organization
- **Generator:** Monolithic notebook (`generator/notebooks/generate.ipynb`) with alternating Markdown headers and Python code cells; each domain cell imports standard libraries locally and relies on prior cell globals (`CONFIG`, `ROOT`, `gt_*`).
- **Services:** Single-file FastAPI apps (`services/<service_name>/main.py`) accompanied by `Dockerfile` and `requirements.txt` (exception: `services/vehicle_api/` omits `requirements.txt` and installs packages directly in `Dockerfile`).
- **Naming:**
  - Operational source CSVs: `src_<domain>.csv` (note singular `src_camera_observation.csv` and `src_social_insurance.csv` vs. plural `src_telecom_customers.csv` and `src_vehicle_registrations.csv`).
  - Ground-truth CSVs: `gt_<entity>.csv`.
  - Synthetic IDs: Zero-padded uppercase prefix strings — `P000001`, `V000001`, `REG000001`, `PA000001`, `C000001`, `SUB000001`, `SIM000001`, `CONTRACT000001`, `IR000001`, `OBS0000001`, `TRIP0000001`.
  - Database tables: `public.vehicle_registrations`, `public.camera_observations`, `public.camera_publisher_state`.

### Configuration & Secrets
- **Generator:** Central merged dictionary `CONFIG` built from 5 layers in Cell 01 (`SYSTEM_CONFIG`, `LOGIC_CONFIG`, `DEFAULT_CONFIG`, `DERIVED_CONFIG`, `USER_CONFIG`, with `USER_CONFIG` highest priority). *Note: Several keys are currently bypassed by hardcoded literals (`KNOWN_ISSUES.md`).*
- **Services:** Read from environment variables (`os.getenv`, `os.environ`) loaded via Docker Compose or `python-dotenv`. API/admin keys enforce `len(key) >= 16` at startup and compare via `hmac.compare_digest()`.

### Randomness Management
- Dedicated `random.Random(CONFIG["seed"] + offset)` per cell/sub-stream (no `np.random` or global `random.*` used in generation). See [`REPRODUCIBILITY.md`](REPRODUCIBILITY.md) for the exact offset map.

### Data Types, Encoding & Unicode
- **File encoding:** UTF-8 with BOM (`utf-8-sig`) for all CSV writes and reads (ensures Vietnamese diacritics render properly in Microsoft Excel on Windows); UTF-8 for JSON reference files.
- **Unicode normalization:** `unicodedata.normalize("NFC", ...)` for stored Vietnamese names; `NFD` + strip combining marks (`Mn`) + `đ → d` for case-insensitive matching (`norm_prov_name`, `norm_text_cw`, `normalize_province`, `province_key`, `remove_diacritics`).
- **Money:** `decimal.Decimal(...).quantize(Decimal("0.01"))` for `insurance_salary` in BHXH.
- **Dates & Datetimes:**
  - Pure dates (`date_of_birth`, `document_issue_date`, `document_expiry_date`, `plate_registration_date`, `insurance_start_date`): Python `date` → ISO `YYYY-MM-DD` in CSV.
  - Exported & API response datetimes (`created_at`, `source_updated_at`, `observed_at`, `sim_activated_at`, `valid_from`): `DD-MM-YYYY HH:MM:SS` in Vietnam local time (`UTC+7`, no timezone suffix, no `T`, no milliseconds).
  - PostgreSQL storage: `TIMESTAMPTZ` loaded with `SET LOCAL DateStyle TO 'ISO, DMY'` and `SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'`.
  - MongoDB storage: Timezone-aware UTC `datetime` (BSON Date), parsed from either `DD-MM-YYYY HH:MM:SS` (assumed `Asia/Ho_Chi_Minh`) or ISO-8601.

### Error Handling & Logging
- **Generator & Loaders:** Fail-fast `ValueError` / `FileNotFoundError` / `RuntimeError` / `assert` with Vietnamese diagnostic messages; loaders roll back transactions on any error and refuse to overwrite non-empty tables.
- **Services:** FastAPI `HTTPException` (`400`, `401`, `409`, `422`, `503`) with English messages; standard `logging` module in `camera_publisher` and `camera_webhook_api`; parameterized SQL (`%s` placeholders and `psycopg.sql.Identifier`) everywhere—zero raw string interpolation of user values.

### Pandas & Performance Conventions
- **Vectorized operations preferred at scale:** Cell 16 (Camera validation via `sort_values` + `.shift()`) and Cell 18 (Identity Matches via `merge(..., validate=...)` + `groupby().cumcount()`) are vectorized for 1M+ rows. *Legacy `iterrows()` loops remain in Cell 14 (`ISS-013`).*
- **Atomic writes:** `safe_to_csv()` writes to a temp file and uses `os.replace()` with a Windows lock fallback (`*_new.csv`).

### Path Handling
- Relative path discovery dynamically scans `Path.cwd().resolve()` and its parents for repository markers (`.git`, `docker-compose.yml`, `output/sources`)—never hardcode absolute user paths or fragile `Path("../..")`.

### Language Conventions
- Code comments and print outputs in `generate.ipynb` and `database/loaders/*.ipynb` are predominantly in **Vietnamese**; service code (`services/*/main.py`) and API error messages are in **English**; repository documentation (`docs/`, `AGENTS.md`, `README.md`) is in **technical English** while preserving Vietnamese domain terms.

---

## 3. Recommended Future Conventions (`PROPOSED` — Not Currently Enforced)

1. **Configuration-first discipline:** Eliminate hardcoded literals for every business parameter declared in `CONFIG`; keep only intrinsic mathematical/domain constants (e.g., 12-digit CCCD length, 24 hours/day) inline with comments.
2. **Modular reusable functions:** Extract generator cells into pure, typed Python functions under `src/` taking explicit `(config, references, rng)` inputs and returning DataFrames without global side effects.
3. **Consistent container hardening:** Run all 4 service containers as non-root (`appuser`, matching `camera_query_api` and `camera_webhook_api`), and add a pinned `requirements.txt` to `services/vehicle_api/` plus a root `pyproject.toml` or `requirements.txt` for notebooks.
4. **Vectorize remaining O(N) loops:** Replace `src_bhxh.iterrows()` assertions in Cell 14 with vectorized pandas set/map checks.
5. **Tooling (if approved):** Adopt `ruff` (lint/format) and `pytest` in CI; do not enforce until added to repo config.
6. **Docstrings & typing:** Add concise docstrings and type hints on all public functions and FastAPI Pydantic models.
