---
title: Development Workflow
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Development Workflow

Step-by-step operational and engineering lifecycle for `synthetic-cross-source-generator` (`CODE-VERIFIED`). Automated CI/CD does **not** exist yet; all validation steps below are executed locally.

---

## 1. Standard Change Lifecycle

1. **Understand the request:** Clarify scope and check [`PROJECT_CONTEXT.md`](PROJECT_CONTEXT.md) / [`PROJECT_STATUS.md`](PROJECT_STATUS.md).
2. **Read relevant docs:** Route via [`AGENTS.md`](../AGENTS.md) or [`INDEX.md`](INDEX.md).
3. **Inspect current implementation:** Locate files/cells using [`REPOSITORY_MAP.md`](REPOSITORY_MAP.md).
4. **Assess contract & RNG impact:** Check [`CONFIGURATION.md`](CONFIGURATION.md), [`DATA_CONTRACTS.md`](DATA_CONTRACTS.md), and [`REPRODUCIBILITY.md`](REPRODUCIBILITY.md).
5. **Plan a minimal change:** Avoid unrelated refactoring or unapproved breaking changes.
6. **Implement:** Edit code/notebooks/configs cleanly.
7. **Validate:** Run notebook assertions, Docker config validation, service smoke tests, or `pytest` (if present).
8. **Inspect generated outputs (if generator changed):** Verify CSV row counts, headers, nullability, and zero GT leakage.
9. **Update documentation:** Follow the [Documentation Synchronization Matrix](../AGENTS.md#8-documentation-synchronization-matrix).
10. **Review diff:** Run `git status` and `git diff` to ensure no secrets, temp files, or unintended notebook errors are staged.

---

## 2. Environment Setup

### 2.1 Local Python Environment (Notebooks)
```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Windows Git Bash:   source .venv/Scripts/activate
# Linux / macOS:      source .venv/bin/activate
pip install pandas numpy "psycopg[binary]" python-dotenv jupyter
```

### 2.2 Docker & `.env` Configuration
```bash
cp .env.example .env
# Edit .env and set passwords & >=16-char keys:
#   POSTGRES_PASSWORD, MONGO_INITDB_ROOT_PASSWORD,
#   CAMERA_WEBHOOK_BEARER_TOKEN, PUBLISHER_TARGET_BEARER_TOKEN,
#   PUBLISHER_ADMIN_KEY, VEHICLE_API_KEY, CAMERA_QUERY_API_KEY
docker compose config --quiet
```

---

## 3. Data Generation Workflow (`generate.ipynb`)

1. Open `generator/notebooks/generate.ipynb`.
2. **Working directory:** May be run from either the repository root or `generator/notebooks/` (Cell 01 scans parent directories for `.git`, `docker-compose.yml`, or `output/`).
3. **Execution order:** Always run on a **fresh kernel** strictly top-to-bottom:
   - Cell 01 (Config) → Cell 03 (Reference Data) → Cell 05 (Person Master + Venn Membership) → Cell 08 (Membership Audit) → Cell 10 (Vehicle) → Cell 12 (Telecom) → Cell 14 (BHXH) → Cell 16 (Camera AI) → Cell 18 (Identity Matches) → Cell 20 (Export CSV).
4. **Warning against out-of-order re-execution:** Re-running a single cell without re-initializing its cell-local RNG (`*_rng`) or upstream DataFrames can corrupt counts or produce inconsistent cross-source joins.
5. **Safe regeneration:** Cell 20 uses atomic temp-file replacement (`safe_to_csv`). On Windows, if a CSV is open in Excel, Cell 20 writes a `*_new.csv` fallback and prints a warning—close spreadsheet viewers before regenerating.

---

## 4. Docker Services & Database Loading Workflow

### Start Core Services (RAM Webhook Mode — Default)
```bash
# Ensure .env has: COMPOSE_PROFILES= and WEBHOOK_STORAGE_MODE=memory
docker compose up -d --build
docker compose ps
```

### Start With MongoDB Persistence
```bash
# Ensure .env has: COMPOSE_PROFILES=mongo and WEBHOOK_STORAGE_MODE=mongo
docker compose up -d --build
docker compose ps
```

### Load Generated CSVs into PostgreSQL
Ensure `synthetic-postgres` is `healthy`, then run the loader notebooks (from either repository root or `database/loaders/`):
1. `database/loaders/load_vehicle_registration.ipynb` (Cell 0 → Cell 2).
2. `database/loaders/load_camera_observation.ipynb` (Cell 1 → Cell 2).

> **Safety guard:** Both loaders intentionally raise `RuntimeError` if the target table already contains rows. To re-import a newly regenerated CSV dataset into a non-production local DB, you must explicitly `TRUNCATE TABLE public.camera_observations;` (and/or `public.vehicle_registrations;`) and reset the Publisher checkpoint (`POST /publisher/reset`) manually. Never drop volumes unless you intend to wipe all DB state.

### Switch Storage Modes Safely
- **Mongo → RAM:**
  1. Pause Publisher: `curl -X POST -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" http://localhost:8001/publisher/stop`
  2. Set `COMPOSE_PROFILES=` and `WEBHOOK_STORAGE_MODE=memory` in `.env`.
  3. Stop MongoDB (preserves `mongo_data` volume) and recreate Webhook:
     ```bash
     docker compose --profile mongo stop mongodb
     docker compose up -d --force-recreate camera-webhook-api
     curl http://localhost:8080/health   # Expect {"status":"ok","storage":"memory"}
     ```
- **RAM → Mongo (+ Optional Backfill):**
  1. Set `COMPOSE_PROFILES=mongo` and `WEBHOOK_STORAGE_MODE=mongo` in `.env`.
  2. Run `docker compose up -d --build`.
  3. Verify `curl http://localhost:8080/health` returns `{"status":"ok","storage":"mongodb"}`.
  4. To backfill all historical PostgreSQL observations into MongoDB (idempotent via `_id = observation_id`):
     ```bash
     curl -X POST http://localhost:8001/publisher/replay \
       -H "Content-Type: application/json" \
       -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" \
       -d '{"confirm": true}'
     ```

*(Note: Automated shell wrappers `scripts/switch_storage_mode.sh` and `scripts/replay_to_mongo.sh` exist in commit `fad9168` but are deleted in the current local working tree.)*

---

## 5. Debugging Procedures

```bash
# Inspect live container status & health
docker compose ps -a

# Tail service logs
docker compose logs -f --tail=100 camera-publisher
docker compose logs -f --tail=100 camera-webhook-api
docker compose logs -f --tail=100 vehicle-api camera-query-api

# Inspect PostgreSQL row counts & publisher checkpoint
docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c \
  "SELECT COUNT(*) FROM public.camera_observations; SELECT * FROM public.camera_publisher_state;"

# Inspect MongoDB event count (when mongo profile is active)
docker compose exec mongodb mongosh -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" \
  --authenticationDatabase admin "$MONGO_DB" --eval "db.camera_events.countDocuments()"
```

See [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) for symptom-to-fix playbooks.

---

## 6. Recommended Workflows Not Yet Automated (`PROPOSED`)

- Automated CI checks on push/PR (`docker compose config --quiet`, `pytest`, notebook smoke test at small `total_persons=500`, markdown link checker).
- Pre-commit hook preventing accidental `.env` commits or unstripped notebook error outputs.
- Scripted schema-diff check comparing `generate.ipynb` export columns against loader DDL and `SOURCE_COLS` / `SOURCE_FIELDS`.
