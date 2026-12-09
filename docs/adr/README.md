---
title: Architecture Decision Records Index
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Architecture Decision Records (ADRs)

This directory captures significant architectural choices in `synthetic-cross-source-generator`.

## Status Policy

- **Accepted:** Explicitly confirmed in commit history or approved project requirements.
- **Observed (AS-IS):** Present in current source code without an explicit historical ADR; documented factually without inventing rationale.
- **Proposed:** Recommended future decision awaiting project-owner approval.
- **Superseded / Deprecated:** Replaced by a newer ADR.

## ADR Register

| ADR | Title | Status | Scope |
|---|---|---|---|
| [0000](0000-template.md) | ADR Template | Reference | Standard structure for new ADRs |
| [0001](0001-canonical-person-master-and-gt-isolation.md) | Canonical Person Master Foundation and Ground Truth Isolation | Accepted (Observed in `d8627c8`–`fad9168`) | Generator, CSVs, Microservices |
| [0002](0002-three-way-venn-source-membership.md) | Exact 3-Way Venn Partitioning for Cross-Source Overlap | Observed (AS-IS) | Generator Cell 05 & 08 |
| [0003](0003-optional-mongodb-and-bounded-ram-webhook.md) | Optional MongoDB Profile, Bounded RAM FIFO Mode, and Explicit Replay | Accepted (`fad9168`) | Docker Compose, Publisher, Webhook |
| [0004](0004-notebook-generation-vs-modular-package.md) | Monolithic Notebook Synthesis vs. Modular `src/` Package | Observed (AS-IS) / Proposed (Future) | Generator Architecture |
