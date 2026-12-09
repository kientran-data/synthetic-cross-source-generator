---
title: Contributing Guide
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Contributing Guide

This guide describes how human developers and AI coding agents should plan, implement, test, and document changes in `synthetic-cross-source-generator`.

---

## 1. Required Reading Before Making Changes

1. [`AGENTS.md`](AGENTS.md) — Non-negotiable engineering invariants and documentation sync rules.
2. [`README.md`](README.md) — Setup, execution workflow, and service endpoints.
3. [`ARCHITECTURE.md`](ARCHITECTURE.md) — System boundaries and pipeline sequence.
4. [`docs/CODING_STANDARDS.md`](docs/CODING_STANDARDS.md) — Observed vs. recommended code conventions.
5. [`docs/DEVELOPMENT_WORKFLOW.md`](docs/DEVELOPMENT_WORKFLOW.md) — Step-by-step development and verification workflow.

---

## 2. Environment Setup

- **Containers:** Install Docker + Docker Compose v2. Copy `.env.example` to `.env` and populate local keys (≥16 chars for API/admin keys). Never commit `.env`.
- **Notebooks:** Create a Python 3.11+ (3.13 recommended) virtual environment and install `pandas`, `numpy`, `psycopg[binary]`, `python-dotenv`, and `jupyter`.
- **Working directory:** Notebooks (`generate.ipynb` and `database/loaders/*.ipynb`) dynamically locate the project root by scanning parent directories for `docker-compose.yml` / `.git` / `output/sources`.

---

## 3. Scope Control & Engineering Expectations

- **Minimal coherent changes:** Keep edits tightly scoped to the task. Avoid opportunistic refactors or renaming existing directories/files (e.g., `road_localtion`, `src_camera_observation.csv`) without explicit migration approval.
- **Configuration-first:** Wire meaningful business parameters to `CONFIG` or environment variables rather than adding hardcoded constants.
- **Determinism:** Use dedicated `random.Random(CONFIG["seed"] + offset)` streams; never use global `random.*` or `datetime.now()` for synthetic data values.
- **Privacy:** Never introduce real individual-level personal records or real credentials into code, tests, reference files, or documentation.

---

## 4. Data Contract & Backward Compatibility Rules

Before changing any CSV column, PostgreSQL column/type, MongoDB document field, or FastAPI route/parameter:
1. Check [`docs/DATA_CONTRACTS.md`](docs/DATA_CONTRACTS.md) and [`docs/GROUND_TRUTH.md`](docs/GROUND_TRUTH.md).
2. Confirm no internal canonical identifier (`person_id`, `vehicle_id`, `registered_owner_person_id`, `trip_id`, `insurance_record_id`) leaks into `output/sources/*.csv` or API responses.
3. Preserve string semantics for digit-only identifiers (CCCD, MSISDN, BHXH, BHYT, ward/province codes, tax tokens) and preserve `DD-MM-YYYY HH:MM:SS` datetime / `YYYY-MM-DD` date formats.
4. Treat column removals, renames, or semantic changes as **breaking changes** requiring explicit project-owner approval and updated loader/API compatibility.

---

## 5. Testing Expectations

See [`docs/TESTING.md`](docs/TESTING.md) for full details.

- **Generator changes:** Execute `generator/notebooks/generate.ipynb` top-to-bottom on a clean kernel and verify all inline assertions (Cells 05, 08, 10, 12, 14, 16, 18) pass without error.
- **Compose / Service changes:** Run `docker compose config --quiet`, rebuild affected containers (`docker compose up -d --build <service>`), and run HTTP health and endpoint verification checks.
- **Automated unit tests:** If a `pytest` suite is restored or added, run `pytest -v tests/` and report exact counts. Never claim unexecuted checks passed.

---

## 6. Documentation Requirements

Every code or config change that alters documented behavior must update the affected documents listed in the [Documentation Synchronization Matrix](AGENTS.md#8-documentation-synchronization-matrix) in `AGENTS.md`. Do not rewrite unrelated documents.

---

## 7. Git & Commit Conventions

- **Observed history (`CODE-VERIFIED` via `git log`):** Recent commits follow Conventional Commits style (`feat:`, `fix:`, `perf:`) on branches `main` and `deploy`. There is no enforced commit hook or CI check in the repository.
- **Proposed convention (`PROPOSED`):** Continue using Conventional Commits (`feat:`, `fix:`, `docs:`, `perf:`, `test:`, `refactor:`, `chore:`), keep generated CSVs (`output/`) and `.env` excluded via `.gitignore`, and clear error cell outputs from notebooks before committing.

---

## 8. Definition of Done

- [ ] Code/config changes adhere to [`AGENTS.md`](AGENTS.md) invariants and [`docs/CODING_STANDARDS.md`](docs/CODING_STANDARDS.md).
- [ ] All relevant inline assertions, Docker config checks, and API/service verifications executed and passing.
- [ ] No ground-truth leakage into operational sources or API payloads.
- [ ] Affected documentation updated and internal links verified.
- [ ] `git status` and `git diff` reviewed; no secrets, temp files, or unintended CSV/notebook overwrites included.
