---
title: "ADR-0004: Monolithic Notebook Synthesis vs. Modular Python Package"
status: proposed
last_verified: 2026-11-26
verified_commit: fad9168
---

# ADR-0004: Monolithic Notebook Synthesis vs. Modular Python Package

## Status
**Observed (AS-IS):** Monolithic Jupyter Notebook (`generator/notebooks/generate.ipynb`).  
**Proposed (Future — P3):** Extract core generation into an importable `src/` Python package + CLI while retaining `generate.ipynb` as a thin interactive driver.

## Context
Currently all configuration, reference loading, entity generation, cross-source projection, inline validation, and CSV export live inside a single 21-cell (~3,250-line) Jupyter notebook (`generator/notebooks/generate.ipynb`).

## Problem
While notebooks accelerate exploratory data inspection and prototyping, a monolithic notebook causes:
- Tight coupling via shared global cell variables (`CONFIG`, `gt_*`, `person_lookup`).
- Fragile out-of-order re-execution risk and hidden RNG state dependencies (`_dummy_seed_keeper`, dead `issue_dates`).
- Inability to unit-test individual generators (e.g., `allocate_source_membership_venn`, `pick_employer`, `calculate_cccd_expiry`) via `pytest` or run headless CI regression checks.
- Noisy Git diffs when notebook execution counts or cell outputs change.

## Decision
- **Current (AS-IS):** Keep `generate.ipynb` intact until P0 config/determinism fixes (`ISS-001`–`ISS-008`) are stabilized.
- **Proposed (P3):** Refactor generator stages into pure, typed Python modules under `src/` (`config`, `reference`, `entities`, `sources`, `noise`, `ground_truth`, `export`, `cli`) and convert `generate.ipynb` into a thin caller displaying summaries and sample tables.

## Alternatives Considered
1. **Keep everything permanently in `generate.ipynb`:** Minimal immediate effort, but blocks CI automation, unit testing, and maintainable noise/benchmark extensions.
2. **Rewrite immediately in P0:** High regression risk before existing config-drift bugs (`ISS-001`–`ISS-006`) are fixed and baseline SHA-256 tests exist.

## Rationale
Stabilizing P0 invariants first establishes a golden deterministic regression baseline; extracting `src/` afterward allows verifying equivalence against the baseline.

## Consequences
- **Positive (once implemented):** Headless CLI runs, fast unit/perturbation tests in CI, clean diffs, reusable library API.
- **Negative:** One-time refactoring effort and need to update `REPOSITORY_MAP.md` and `DEVELOPMENT_WORKFLOW.md`.

## Trade-offs
Accepts short-term notebook coupling in P0–P1 to avoid risky big-bang refactoring before requirements (`OD-03`–`OD-06`) are settled.

## Affected Components
- `generator/notebooks/generate.ipynb`
- Proposed `src/` package and `pyproject.toml` (not yet created)

## Validation
Golden dataset comparison (identical outputs modulo `created_at` fix) between monolithic notebook and extracted package for `seed=42` at small scale (`N=1,000`).

## References
- [`ARCHITECTURE.md`](../../ARCHITECTURE.md#7-intended-vs-recommended-future-architecture-proposed), [`docs/KNOWN_ISSUES.md`](../KNOWN_ISSUES.md) (`ISS-012`), [`docs/ROADMAP.md`](../ROADMAP.md).
