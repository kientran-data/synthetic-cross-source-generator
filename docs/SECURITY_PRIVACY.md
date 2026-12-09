---
title: Security and Privacy Guidelines
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Security & Privacy

Documents the repository's synthetic-only data policy, residual privacy/collision risks, ground-truth access boundaries, credential handling, and verified application security findings (`CODE-VERIFIED`).

---

## 1. Synthetic-Only Data Policy

- **Strict prohibition:** Never ingest, commit, or sample real individual-level citizen, subscriber, patient, or vehicle-owner records anywhere in this repository.
- **Public/compiled reference catalogues only:** `generator/data/reference/` contains aggregate/catalogue data (names, 54 ethnicities, administrative divisions, OSM street/road geometry, hospital lists, VNR500 corporate names, vehicle models). None represent real personal profiles.
- **Documentation hygiene:** Never paste real `.env` secrets, passwords, API keys, or unnecessary bulk generated records into Markdown files, commit messages, or logs.

---

## 2. Residual Privacy, Collision & Contactability Risks

> **Synthetic data does NOT automatically carry zero privacy or operational risk.**

| Risk Area | Current Behavior (`CODE-VERIFIED`) | Risk & Mitigation (`PROPOSED`) |
|---|---|---|
| **Plausible CCCD & BHXH collisions** | 12-digit CCCDs (`[prov_3][century][yy][rand_6]`) and 10-digit BHXH numbers follow real Vietnamese structural formats. | Random 6- or 8-digit suffixes can coincidentally collide with real citizens' IDs. Always label datasets clearly as `SYNTHETIC` and never mix with production registries. |
| **Contactable phone numbers** | 10-digit MSISDNs use valid Vietnamese carrier prefixes (`03x`, `07x`, `08x`, `09x`, `05x`) + 7 random digits. | **Contactability hazard:** Automated SMS/voice/WhatsApp systems pointed at synthetic CSVs could dial real Vietnamese subscribers. Never connect generated phones to live telecom gateways; consider reserved/non-routable test ranges for external demos. |
| **Contactable Gmail addresses** | Emails are generated as `<given>.<family><yy>@gmail.com` (`Cell 05 L437`). | Common Vietnamese name + birth-year combinations on `@gmail.com` very likely correspond to real inboxes. **Recommendation:** Switch to RFC 2606 reserved domains (`@example.com` / `@synthetic.invalid`) if datasets are shared externally or used with email-capable pipelines. |
| **Real company & hospital names** | `employer_name`, `employer_tax_token` (VNR500), and `initial_care_facility` use real Vietnamese organizational names. | Generated employment/salary/hospital associations are completely fictional (`employer_occupation_rules.json` explicitly notes synthetic purpose). |

---

## 3. Ground Truth Isolation & Evaluation Leakage Boundaries

- **Directory separation:** Operational datasets live in `output/sources/`; canonical tables and match manifests live in `output/ground_truth/`.
- **Strict column exclusion (`CODE-VERIFIED`):** Source CSVs and all 4 HTTP APIs exclude `person_id`, `vehicle_id`, `registered_owner_person_id`, `trip_id`, `insurance_record_id`, and `source_row_index`.
- **Database isolation:** Only `src_vehicle_registrations.csv` and `src_camera_observation.csv` are loaded into PostgreSQL; zero ground-truth tables are loaded into PostgreSQL or MongoDB.
- **Sharing rule:** When publishing a benchmark dataset for external evaluation, distribute `output/sources/` to participants and withhold `output/ground_truth/` in a separate evaluation boundary.

---

## 4. Application & Infrastructure Security Audit (`CODE-VERIFIED`)

### Implemented Safeguards
- **Localhost-only bindings:** All 6 Docker Compose port mappings bind strictly to `127.0.0.1` (`docker-compose.yml`).
- **Timing-safe secret comparison:** All 4 services use `hmac.compare_digest()` for API key, admin key, Bearer token, and `Idempotency-Key` checks.
- **Minimum key length:** `VEHICLE_API_KEY`, `CAMERA_QUERY_API_KEY`, and `PUBLISHER_ADMIN_KEY` enforce `len >= 16` at startup.
- **Parameterized SQL:** All PostgreSQL queries across services and loaders use `%s` bound parameters and `psycopg.sql.Identifier` (no SQL injection via user query params).
- **SSRF protection (`camera_publisher`):** `verify_target()` enforces an explicit `PUBLISHER_ALLOWED_HOSTS` allowlist, blocks credentials/queries/fragments in URLs, disables redirects (`follow_redirects=False`), and disables plain HTTP unless `PUBLISHER_ALLOW_HTTP=true`.
- **Git exclusions:** `.gitignore` ignores `.env`, `.env.*` (except `.env.example`), `output/`, and `scratch/`.

### Verified Security Weaknesses (Documented, Not Modified)
1. **Unauthenticated `GET /received` (`ISS-015` — Medium):** `services/camera_webhook_api/main.py` calls `check_auth()` on `POST /api/camera/events` only. `GET /received` exposes operational counts and the last 5 full camera observation payloads without Bearer authentication.
2. **Optional Bearer auth outside Compose (`ISS-015` — Low):** If `CAMERA_WEBHOOK_BEARER_TOKEN` is unset when running `camera_webhook_api` directly outside Docker Compose, `check_auth()` silently allows unauthenticated POSTs (`docker-compose.yml` prevents this via `${CAMERA_WEBHOOK_BEARER_TOKEN:?...}`).
3. **Root containers (`ISS-017` — Low):** `services/vehicle_api/Dockerfile` and `services/camera_publisher/Dockerfile` run Uvicorn as `root`, whereas `camera_query_api` and `camera_webhook_api` run as non-root `appuser`.
4. **Plaintext `.env` & HTTP in local Compose:** `PUBLISHER_ALLOW_HTTP=true` is standard for local Docker network traffic (`http://camera-webhook-api:8080`) but must be disabled (`false`) with TLS in any non-local deployment.
5. **Historical `.env.example` cleanup:** Commit `e7be6ee` previously committed hardcoded development passwords/keys in `.env.example`; commit `fad9168` replaced them with safe non-functional placeholders. Treat any previously committed dev strings as compromised and rotate local `.env` secrets before any shared deployment.
