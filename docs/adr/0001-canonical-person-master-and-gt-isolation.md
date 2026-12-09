---
title: "ADR-0001: Canonical Person Master Foundation and Ground Truth Isolation"
status: accepted
last_verified: 2026-11-26
verified_commit: fad9168
---

# ADR-0001: Canonical Person Master Foundation and Ground Truth Isolation

## Status
**Accepted** (implemented across commits `d8627c8` through `fad9168`, `CODE-VERIFIED`).

## Context
The generator synthesizes four distinct Vietnamese data domains (BHXH/BHYT, Telecom, Vehicle Registrations, Camera AI) that must represent overlapping real-world entities while serving as evaluation benchmarks for Entity Resolution and Record Linkage.

## Problem
If each source were synthesized independently, cross-source identity consistency would break. Conversely, if canonical entity IDs (`person_id`, `vehicle_id`, `trip_id`) were included in operational source CSVs or APIs, downstream matching algorithms would suffer catastrophic data leakage.

## Decision
1. Generate canonical entities first (`gt_person_master`, `gt_vehicles`, `gt_cameras`) with immutable internal keys (`person_id`, `vehicle_id`, `camera_id`, `trip_id`).
2. Project operational source datasets (`output/sources/*.csv`) strictly from canonical entities while stripping all internal canonical identifiers.
3. Enforce isolation at both export time (inline assertions in `generate.ipynb` Cells 10, 12, 14, 16) and serving time (explicit 21-column `SOURCE_COLS` whitelist in `services/camera_publisher/main.py` and exact `SOURCE_FIELDS` check in `services/camera_webhook_api/main.py`).

## Alternatives Considered
1. **Independent source generation + post-hoc linkage:** Rejected; cannot guarantee consistent Vietnamese names, DOBs, CCCDs, addresses, and occupations across domains.
2. **Single combined CSV with an `is_gt` column flag:** Rejected; high risk of accidental leakage into ML/linkage pipelines and incompatible with realistic downstream source schemas.

## Rationale
Separating canonical ground truth (`output/ground_truth/`) from operational projections (`output/sources/`) ensures clean source contracts today and enables a future deterministic noise/mutation layer without corrupting authoritative evaluation truth.

## Consequences
- **Positive:** Zero GT leakage verified across all 4 sources and 4 HTTP APIs; clean relational foundation for multi-source simulation.
- **Negative:** Requires exporting complete record-to-entity mappings for every source—currently incomplete because `gt_telecom_customers`, `gt_subscriptions`, `gt_sim_cards`, and `gt_insurance_records` remain in-memory only (`ISS-008`).

## Trade-offs
Additional memory and disk overhead (12 exported CSVs instead of 4) in exchange for strict benchmark integrity.

## Affected Components
- `generator/notebooks/generate.ipynb` (Cells 05, 10, 12, 14, 16, 18, 20)
- `output/sources/*.csv`, `output/ground_truth/*.csv`
- `services/camera_publisher/main.py` (`SOURCE_COLS`), `services/camera_webhook_api/main.py` (`SOURCE_FIELDS`)

## Validation
- Inline banned-column assertions in `generate.ipynb` Cells 10, 12, 14, 16.
- Strict schema checks in `database/loaders/*.ipynb` and Webhook `validate_and_normalize()`.

## References
- [`docs/GROUND_TRUTH.md`](../GROUND_TRUTH.md), [`docs/DATA_CONTRACTS.md`](../DATA_CONTRACTS.md), [`docs/KNOWN_ISSUES.md`](../KNOWN_ISSUES.md) (`ISS-008`).
