---
title: Configuration Reference
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Configuration Reference

Complete inventory of every configuration parameter across **`generator/notebooks/generate.ipynb`** (Cell 01) and **Docker / Microservices** (`docker-compose.yml`, `.env.example`, `services/*/main.py`). Every entry is `CODE-VERIFIED` and explicitly distinguishes **declared** values from **effective runtime behavior**.

---

## 1. Generator Configuration (`generator/notebooks/generate.ipynb`, Cell 01)

Cell 01 merges five dictionaries in ascending priority order:
```python
CONFIG = {**SYSTEM_CONFIG, **LOGIC_CONFIG, **DEFAULT_CONFIG, **DERIVED_CONFIG, **USER_CONFIG}
```
Note: Earlier historical docs referred to `TARGET_CONFIG`; in the current codebase (`fad9168`), it has been replaced by `USER_CONFIG`, `DERIVED_CONFIG`, and `DEFAULT_CONFIG`.

### 1.1 `USER_CONFIG` (12 Core User Parameters)

| Parameter | Type | Default | Unit | Constraints | Meaning | Consumer | Status | Dependencies / Effect | Validation |
|---|---|---|---|---|---|---|---|---|---|
| `total_persons` | `int` | `50_000` | count | `> 0` | Canonical population size (`N`) | Cell 01, 05 | **ACTIVE** | Scales `gt_person_master`, `gt_source_membership`, and all coverage targets | Cell 05 `assert len(gt_person_master) == CONFIG["total_persons"]` |
| `bhxh_coverage_rate` | `float` | `0.70` | proportion of `N` | `[0.0, 1.0]` | Share of population with BHXH (`B = round(N * r)`) | Cell 01, 05 (`allocate_source_membership_venn`) | **ACTIVE** | Must satisfy Venn feasibility | Cell 08 exact count assertion |
| `telecom_coverage_rate` | `float` | `0.50` | proportion of `N` | `[0.0, 1.0]` | Share of population with Telecom (`T = round(N * r)`) | Cell 01, 05 | **ACTIVE** | Must satisfy Venn feasibility | Cell 08 exact count assertion |
| `vehicle_owner_rate` | `float` | `0.25` | proportion of `N` | `[0.0, 1.0]` | Share of population owning ≥1 vehicle (`V = round(N * r)`) | Cell 01, 05 | **ACTIVE** | Requires `total_vehicles >= V` | Cell 05 `ValueError`; Cell 08 & 10 assertions |
| `bhxh_telecom_overlap_rate` | `float` | `0.30` | proportion of **`N`** | `[0.0, 1.0]` | `BT = round(N * r)` — **denominator is total population `N`** | Cell 01, 05 | **ACTIVE** | `BT <= min(B, T)` | Cell 05 feasibility check; Cell 08 assertion |
| `bhxh_vehicle_overlap_rate` | `float` | `0.60` | proportion of **`V`** | `[0.0, 1.0]` | `BV = round(V * r)` — **denominator is vehicle owners `V`**, NOT `N` | Cell 01, 05 | **ACTIVE** | `BV <= min(B, V)` | Cell 05 & 08 assertions |
| `telecom_vehicle_overlap_rate` | `float` | `0.50` | proportion of **`V`** | `[0.0, 1.0]` | `TV = round(V * r)` — **denominator is vehicle owners `V`** | Cell 01, 05 | **ACTIVE** | `TV <= min(T, V)` | Cell 05 & 08 assertions |
| `bhxh_telecom_vehicle_overlap_rate` | `float` | `0.30` | proportion of **`V`** | `[0.0, 1.0]` | `BTV = round(V * r)` — **denominator is vehicle owners `V`** | Cell 01, 05 | **ACTIVE** | `BTV <= min(BT, BV, TV)` | Cell 05 & 08 assertions |
| `total_vehicles` | `int` | `50_000` | count | `>= round(N * vehicle_owner_rate)` | Total vehicles/registrations/plates generated | Cell 05, 10 | **ACTIVE** | Each owner gets 1 vehicle, remainder distributed randomly | Cell 05 `ValueError`; Cell 10 row count assertion |
| `vehicle_motorcycle_rate` | `float` | `0.90` | proportion | `[0.0, 1.0]` | Share of `total_vehicles` that are `Xe máy` | Cell 01, 10 | **ACTIVE** | Auto-derives `vehicle_car_rate`; sum must equal `1.0 ± 1e-6` | Cell 10 exact count assertions |
| `total_observations` | `int` | `50_000` | count | `> 0` | Target ANPR observations in `src_camera_observation` & `gt_camera_observations` | Cell 16 | **ACTIVE** | Must be feasible given vehicle pool & cooldown window | Cell 16 `assert len == total_obs_target` |
| `cameras_per_road` | `int` | `5` | count/road | `>= 1` | Expected cameras per selected road | Cell 16 | **ACTIVE** | Must **exactly** equal camera count per road in `camera_road_catalog.json` (currently 5) | Cell 16 raises `ValueError` on mismatch |

### 1.2 `DERIVED_CONFIG` & `DEFAULT_CONFIG`

| Parameter | Group | Type | Default | Unit | Constraints | Consumer | Status | Notes |
|---|---|---|---|---|---|---|---|---|
| `vehicle_car_rate` | `DERIVED_CONFIG` | `float` | `round(1.0 - vehicle_motorcycle_rate, 4)` (`0.10`) | proportion | `motorcycle + car == 1.0` | Cell 10 | **ACTIVE** | Derived from `USER_CONFIG` |
| `vehicle_car_white_plate_rate` | `DEFAULT_CONFIG` | `float` | `0.83` | proportion of cars | `white + yellow == 1.0` | Cell 10 | **ACTIVE** | Motorcycles are always white (`Trắng`) |
| `vehicle_car_yellow_plate_rate` | `DEFAULT_CONFIG` | `float` | `0.17` | proportion of cars | `white + yellow == 1.0` | Cell 10 | **ACTIVE** | Commercial yellow plates for cars |
| `camera_selected_roads` | `DEFAULT_CONFIG` | `dict[str, list[str]]` | `{"hanoi": ["Phạm Văn Đồng", "Võ Chí Công"], "ho_chi_minh": ["Võ Văn Kiệt", "Mai Chí Thọ"]}` | road names | Must exist in `camera_road_catalog.json` | Cell 16 | **ACTIVE** | 4 roads × 5 cameras = 20 cameras |
| `camera_multi_camera_trip_rate` | `DEFAULT_CONFIG` | `float` | `0.65` | probability | `[0, 1]` | Cell 16 | **ACTIVE** | Probability a trip spans `2..max_cams_per_trip` consecutive cameras |
| `camera_max_cameras_per_trip` | `DEFAULT_CONFIG` | `int` | `4` | count | `>= 1` | Cell 16 | **ACTIVE** | Capped by corridor camera count and remaining observations |
| `camera_speed_min_kph` | `DEFAULT_CONFIG` | `float` | `25` | km/h | `> 0`, `<= max` | Cell 16 | **ACTIVE** | Uniform speed lower bound per trip |
| `camera_speed_max_kph` | `DEFAULT_CONFIG` | `float` | `55` | km/h | `>= min` | Cell 16 | **ACTIVE** | Uniform speed upper bound per trip |
| `camera_intercity_min_gap_hours` | `DEFAULT_CONFIG` | `float` | `12` | hours | `>= 0` | Cell 16 | **ACTIVE** | Cooldown before same vehicle appears in another city |
| `camera_same_city_min_gap_minutes` | `DEFAULT_CONFIG` | `float` | `10` | minutes | `>= 0` | Cell 16 | **ACTIVE** | Cooldown before same vehicle starts new trip in same city |
| `camera_observation_start` | `DEFAULT_CONFIG` | `str` (ISO-8601) | `"2026-10-20T06:00:00+07:00"` | timestamp | Timezone required; `< end - 2h` | Cell 16 | **ACTIVE** | Observation window start |
| `camera_observation_end` | `DEFAULT_CONFIG` | `str` (ISO-8601) | `"2026-10-26T22:00:00+07:00"` | timestamp | Timezone required; `> start + 2h` | Cell 16 | **ACTIVE** | 2-hour tail reserve for trip completion |
| `camera_update_delay_min_seconds` | `DEFAULT_CONFIG` | `int` | `0` | seconds | `>= 0` | Cell 16 | **ACTIVE** | Lower bound for `source_updated_at - observed_at` |
| `camera_update_delay_max_seconds` | `DEFAULT_CONFIG` | `int` | `180` | seconds | `>= min` | Cell 16 | **ACTIVE** | Upper bound for `source_updated_at - observed_at` |

### 1.3 `LOGIC_CONFIG` (⚠️ Multiple Parameters Currently Bypassed!)

| Parameter | Type | Default | Consumer | Status | Actual Runtime Behavior (`CODE-VERIFIED`) |
|---|---|---|---|---|---|
| `telecom_sim_choices` | `list[int]` | `[1, 2, 3]` | Cell 12 L59 | **ACTIVE** | Controls SIM count options per customer |
| `telecom_sim_weights` | `list[int]` | `[75, 20, 5]` | Cell 12 L60 | **ACTIVE** | Controls SIM count weights (75% / 20% / 5%) |
| `telecom_plan_types` | `list[str]` | `["Trả trước", "Trả sau"]` | *(none)* | **IGNORED (`ISS-004`)** | Cell 12 L91–93 hardcodes `["Trả trước", "Trả sau"]` |
| `telecom_prepaid_plans` | `list[str]` | `["PRE_BASIC", "PRE_DATA", "PRE_COMBO"]` | *(none)* | **IGNORED (`ISS-004`)** | Cell 12 L96–98 hardcodes the same list |
| `telecom_postpaid_plans` | `list[str]` | `["POST_BASIC", "POST_DATA", "POST_COMBO"]` | *(none)* | **IGNORED (`ISS-004`)** | Cell 12 L100–102 hardcodes the same list |
| `telecom_interests` | `list[str]` | `cleaned_hobbies` (165 items) | Cell 12 L24 | **ACTIVE** | Loaded from `hobbies.json` in Cell 01 |
| `bhxh_salary_min_hundred_k` | `int` | `50` (5M VND) | *(none)* | **IGNORED (`ISS-003`)** | Cell 14 L285 hardcodes `bhxh_rng.randint(50, 300)` |
| `bhxh_salary_max_hundred_k` | `int` | `300` (30M VND) | *(none)* | **IGNORED (`ISS-003`)** | Cell 14 L285 hardcodes `300` |
| `bhxh_multi_period_rate` | `float` | `0.15` | *(none)* | **IGNORED / MISMATCH (`ISS-001`)** | Cell 14 L193 hardcodes `0.20` (**20% actual vs 15% declared!**) |
| `kinh_ethnicity_prob` | `float` | `0.8532` | *(none)* | **IGNORED (`ISS-002`)** | Cell 05 derives weights directly from `vietnam_ethnicities_reference.json` (Kinh = `85.32%`) and asserts `0.83 <= kinh_ratio <= 0.87` |
| `birth_year_min` | `int` | `1950` | *(none)* | **IGNORED (`ISS-002`)** | Cell 05 L119 hardcodes `start_date = date(1950, 1, 1)` |
| `birth_year_max` | `int` | `2005` | *(none)* | **IGNORED (`ISS-002`)** | Cell 05 L120 hardcodes `end_date = date(2005, 12, 31)` |
| `as_of_date` | `date` | `date(2026, 10, 26)` | Cell 12 L27, Cell 14 L21 | **PARTIALLY ACTIVE (`ISS-005`)** | Used in Telecom & BHXH, **bypassed** in Cell 10 L184 (`as_of = date(2026, 10, 26)`) |
| `cccd_issue_start` | `date` | `date(2021, 1, 1)` | *(none)* | **IGNORED (`ISS-002`)** | Cell 05 L124 & Cell 10 L121 hardcode `date(2021, 1, 1)` |
| `cccd_issue_end` | `date` | `date(2025, 12, 31)` | *(none)* | **IGNORED (`ISS-002`)** | Cell 05 L125 & Cell 10 L122 hardcode `date(2025, 12, 31)` |
| `can_cuoc_2023_effective_date` | `date` | `date(2024, 7, 1)` | Cell 05 L457/556, Cell 12 L261 | **ACTIVE** | Switches issuing authority between old CCCD and new Căn cước |
| `can_cuoc_2023_issue_place` | `str` | `"Bộ Công an"` | Cell 05, Cell 12 | **ACTIVE** | Issue place for dates `>= 2024-07-01` |
| `cccd_chip_issue_place` | `str` | `"Cục Cảnh sát QLHC về TTXH"` | Cell 05, Cell 12 | **ACTIVE** | Issue place for dates `< 2024-07-01` |
| `telecom_active_start` | `date` | `date(2024, 1, 1)` | Cell 12 L26 | **ACTIVE** | Lower bound for `sim_activated_at` |
| `earliest_work_date` | `date` | `date(2010, 1, 1)` | *(none)* | **IGNORED (`ISS-003`)** | Cell 14 L175 hardcodes `date(2010, 1, 1)` |

### 1.4 `SYSTEM_CONFIG`

| Parameter | Type | Default | Consumer | Status | Notes |
|---|---|---|---|---|---|
| `seed` | `int` | `42` | Cells 01, 05, 10, 12, 14, 16 | **ACTIVE** | Base seed for 9 derived `random.Random` streams |
| `write_csv` | `bool` | `True` | Cell 20 L1 | **ACTIVE** | Toggles CSV export block |
| `write_postgres` | `bool` | `False` | Cell 01 L177 (`WRITE_POSTGRES`) | **UNUSED (`ISS-004`)** | Never read again; PostgreSQL loading uses `database/loaders/*.ipynb` |
| `output_filenames` | `dict[str, str]` | 9 filename keys | Cell 20 L17–64 | **PARTIALLY ACTIVE** | Used for 9 files; `gt_vehicles.csv`, `gt_vehicle_registrations.csv`, `gt_plate_assignments.csv` are hardcoded in Cell 20 L59–61 |

---

## 2. Mathematical Feasibility Constraints (3-Way Venn Membership)

Enforced in `allocate_source_membership_venn()` (Cell 05 L129–249). Given `N = total_persons`:
- `B = round(N * bhxh_coverage_rate)`
- `T = round(N * telecom_coverage_rate)`
- `V = round(N * vehicle_owner_rate)` — **must satisfy `total_vehicles >= V`**
- `BT = round(N * bhxh_telecom_overlap_rate)` — **note denominator is `N`**
- `BV = round(V * bhxh_vehicle_overlap_rate)`, `TV = round(V * telecom_vehicle_overlap_rate)`, `BTV = round(V * bhxh_telecom_vehicle_overlap_rate)` — **note denominator is `V`**

All 8 disjoint regions must be non-negative integers summing to `N`:
1. `only_btv = BTV >= 0`
2. `only_bt = BT - BTV >= 0`
3. `only_bv = BV - BTV >= 0`
4. `only_tv = TV - BTV >= 0`
5. `only_b = B - BT - BV + BTV >= 0`
6. `only_t = T - BT - TV + BTV >= 0`
7. `only_v = V - BV - TV + BTV >= 0`
8. `none = N - (B + T + V - BT - BV - TV + BTV) >= 0`

Any negative region or violation of `BT <= min(B, T)`, `BV <= min(B, V)`, `TV <= min(T, V)`, `BTV <= min(BT, BV, TV)` raises `ValueError` immediately.

---

## 3. Hardcoded Constants Not Exposed in `CONFIG` (`CODE-VERIFIED`)

- **Cell 05:** 16 Vietnamese surnames; house number range `1–299` (+10% suffix `A`/`B`/`C`); fallback ward `Tổ dân phố`/`Thôn 1–30`; email domain `@gmail.com`; `kinh_ratio` assertion band `[0.83, 0.87]`.
- **Cell 10:** `registration_start = date(2026, 1, 1)`; `created_at` office hours `08:00–16:59`; allowed plate letters `"ABCDEFGHKLMNPSTUVXYZ"` (20 chars).
- **Cell 12:** Hourly SIM activation weight vector (24 entries); ICCID prefix `"898401"` and IMSI prefix `"45204"` fixed across all operators (`ISS-010`).
- **Cell 14:** `optional_end()` 65% open-ended probability and retirement age `60`; single-period upper bound `date(2026, 6, 1)`; two-period minimum gaps (180d duration, 30d break, 730d total window); BHYT cutoff `date(2021, 4, 1)`; civilian/support 80/20 split and 5% police/military support rate.
- **Cell 16:** Tail reserve `2 hours`; `max_trip_attempts = 100`, `max_vehicle_attempts = 200`; `confidence_score` uniform `[0.92, 0.99]`; default camera `installation_date = "2025-06-15"`, `fps = 30`.

---

## 4. Docker Compose & Microservice Environment Variables (`.env`)

| Variable | Declared In | Default (Compose / Code) | Constraints | Consumers | Status & Precedence Notes |
|---|---|---|---|---|---|
| `POSTGRES_DB` | `.env`, `docker-compose.yml` | `synthetic_db` | non-empty | postgres, vehicle-api, camera-publisher, camera-query-api, loaders | **ACTIVE** |
| `POSTGRES_USER` | `.env`, `docker-compose.yml` | `synthetic_user` | non-empty | Same as above | **ACTIVE** |
| `POSTGRES_PASSWORD` | `.env`, `docker-compose.yml` | *(required)* | non-empty | Same as above (`os.environ["POSTGRES_PASSWORD"]`) | **ACTIVE** — crashes if missing |
| `POSTGRES_HOST` / `POSTGRES_PORT` | `docker-compose.yml` / code | `postgres` (Docker), `127.0.0.1` (local) / `5432` | valid host/port | All Postgres clients | **ACTIVE** |
| `COMPOSE_PROFILES` | `.env` | empty (`.env.example`) | `""` or `"mongo"` | Docker Compose (`mongodb` service profile) + fallback for `WEBHOOK_STORAGE_MODE` | **ACTIVE** |
| `WEBHOOK_STORAGE_MODE` | `.env`, `docker-compose.yml` | `${WEBHOOK_STORAGE_MODE:-${COMPOSE_PROFILES:-memory}}` | `"memory"` or `"mongo"` | `camera-webhook-api` | **ACTIVE — PRECEDENCE PITFALL (`ISS-014`):** `.env.example` sets `WEBHOOK_STORAGE_MODE=memory` explicitly, which overrides `COMPOSE_PROFILES=mongo` unless updated together! |
| `MEMORY_MAX_SEEN_IDS` | `.env`, `docker-compose.yml` | `10000` | int `1..1_000_000` | `camera-webhook-api` (`memory` mode only) | **ACTIVE** |
| `MONGO_INITDB_ROOT_USERNAME` | `.env`, `docker-compose.yml` | `""` (`camera_admin` in `.env.example`) | Required in `mongo` mode | `mongodb`, mapped to `MONGO_USERNAME` in `camera-webhook-api` | **ACTIVE** |
| `MONGO_INITDB_ROOT_PASSWORD` | `.env`, `docker-compose.yml` | `""` | Required in `mongo` mode | `mongodb`, mapped to `MONGO_PASSWORD` in `camera-webhook-api` | **ACTIVE** |
| `MONGO_URI` | `docker-compose.yml` | `""` | Optional full URI | `camera-webhook-api` (`build_mongo_uri()`) | **ACTIVE** — overrides host/user/pass when non-empty |
| `MONGO_DB` | `.env`, `docker-compose.yml` | `synthetic_camera` | non-empty | `camera-webhook-api` | **ACTIVE** |
| `MONGO_COLLECTION` | `.env`, `docker-compose.yml` | `camera_events` | non-empty | `camera-webhook-api` | **ACTIVE** |
| `CAMERA_WEBHOOK_BEARER_TOKEN` | `.env`, `docker-compose.yml` | *(required in Compose)* | non-empty (optional in bare Python) | `camera-webhook-api` (`POST /api/camera/events` only) | **ACTIVE** — must match `PUBLISHER_TARGET_BEARER_TOKEN` |
| `PUBLISHER_ADMIN_KEY` | `.env`, `docker-compose.yml` | *(required)* | `len >= 16` | `camera-publisher` (`X-Admin-Key`) | **ACTIVE** — startup raises `RuntimeError` if `< 16` |
| `PUBLISHER_ALLOWED_HOSTS` | `.env`, `docker-compose.yml` | *(required)* | comma-separated hostnames | `camera-publisher` (`verify_target`) | **ACTIVE** — startup raises `RuntimeError` if empty |
| `PUBLISHER_ALLOW_HTTP` | `.env`, `docker-compose.yml` | `false` | `true`/`1`/`yes` | `camera-publisher` | **ACTIVE** — must be `true` for internal `http://camera-webhook-api:8080` |
| `PUBLISHER_TARGET_BEARER_TOKEN` | `.env`, `docker-compose.yml` | `""` | string | `camera-publisher` | **ACTIVE** — sent as `Authorization: Bearer ...` |
| `VEHICLE_API_KEY` | `.env`, `docker-compose.yml` | *(required)* | `len >= 16` | `vehicle-api` (`X-API-Key`) | **ACTIVE** |
| `CAMERA_QUERY_API_KEY` | `.env`, `docker-compose.yml` | *(required)* | `len >= 16` | `camera-query-api` (`X-API-Key`) | **ACTIVE** |

### Service-Internal Hardcoded Limits (`CODE-VERIFIED`)
- `camera_publisher`: `MAX_REQUESTS_PER_SECOND = 500`, `MAX_RECORDS_PER_REQUEST = 100`, `MAX_IN_FLIGHT = 25`, `MAX_RETRIES = 3`, HTTP timeout `10.0s`.
- `camera_webhook_api`: Max `1000` events per batch request, `last_five = deque(maxlen=5)`, MongoDB startup retry `30 × 2s = 60s`.
- `vehicle_api` & `camera_query_api`: `limit` `1..100` (default `20`), `offset >= 0`.
