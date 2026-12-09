---
title: "ADR-0002: Exact 3-Way Venn Partitioning for Cross-Source Overlap"
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# ADR-0002: Exact 3-Way Venn Partitioning for Cross-Source Overlap

## Status
**Observed (AS-IS)** — implemented in `generator/notebooks/generate.ipynb` Cell 05 (`allocate_source_membership_venn`) and verified in Cell 08 (`CODE-VERIFIED`).

## Context
Cross-source entity resolution benchmarks require exact, predictable overlap across BHXH (`B`), Telecom (`T`), and Vehicle Owners (`V`), rather than noisy independent Bernoulli coin flips that drift from target overlap counts.

## Problem
Independent random membership flags cannot simultaneously guarantee target single-source coverages (`B`, `T`, `V`), pairwise overlaps (`BT`, `BV`, `TV`), and triple overlap (`BTV`), and can silently produce mathematically impossible combinations.

## Decision
Partition the shuffled list of `N = total_persons` IDs into **8 disjoint Venn regions** (`only_btv`, `only_bt`, `only_bv`, `only_tv`, `only_b`, `only_t`, `only_v`, `none`) using inclusion–exclusion arithmetic, validating `total_vehicles >= V`, pairwise bounds, non-negativity of every region, and `sum(regions) == N` before assigning membership flags in `gt_source_membership`.

## Alternatives Considered
1. **Independent Bernoulli sampling per source:** Simpler, but fails exact overlap control and cannot specify arbitrary pairwise correlations.
2. **Sequential conditional sampling:** Prone to rounding drift and harder to validate feasibility upfront.

## Rationale
Disjoint Venn slicing guarantees exact target counts (zero stochastic drift), fails fast with descriptive `ValueError` diagnostics on infeasible configs, and provides a single source of truth consumed by Cells 05, 08, 10, 12, 14, and 18.

## Consequences
- **Positive:** 100% deterministic, exact counts verified by Cell 08 assertions; deterministic seed isolation (`CONFIG["seed"] + 4`).
- **Negative:** Asymmetric denominator convention (`bhxh_telecom_overlap_rate` is a fraction of `N`, whereas `*_vehicle_overlap_rate` parameters are fractions of `V`) can surprise users if undocumented.

## Trade-offs
Requires upfront mathematical consistency across all 7 coverage/overlap parameters.

## Affected Components
- `generator/notebooks/generate.ipynb` (Cell 01 `USER_CONFIG`, Cell 05 `allocate_source_membership_venn`, Cell 08 verification)
- `output/ground_truth/gt_source_membership.csv`

## Validation
- Cell 08 asserts exact equality of `B`, `T`, `V`, `BT`, `BV`, `TV`, `BTV` against `membership_targets`.

## References
- [`docs/CONFIGURATION.md`](../CONFIGURATION.md#2-mathematical-feasibility-constraints-3-way-venn-membership), [`docs/GROUND_TRUTH.md`](../GROUND_TRUTH.md).
