---
title: Documentation Index
status: current
last_verified: 2026-11-26
verified_commit: fad9168
---

# Documentation Index

Central navigation hub for `synthetic-cross-source-generator`. Documentation is organized into four progressive-disclosure layers so human developers and AI agents load only what their task requires.

---

## 1. Complete Document Catalog

### Layer 1 — Bootstrap Context

| Document | Purpose | Primary Audience | When to Consult |
|---|---|---|---|
| [`AGENTS.md`](../AGENTS.md) | Actionable engineering rules, invariants, doc sync matrix, DoD | AI coding agents | Every AI session before any inspection or edit |
| [`README.md`](../README.md) | Executive summary, setup, quick start, verified API commands | Humans & AI | First-time onboarding or running services |
| [`AI_HANDOFF.md`](AI_HANDOFF.md) | Compact (~1,200-word) self-contained session bootstrap | AI coding agents | Resuming work with minimal token overhead |

### Layer 2 — Architecture, Navigation & Engineering Practices

| Document | Purpose | Primary Audience | When to Consult |
|---|---|---|---|
| [`ARCHITECTURE.md`](../ARCHITECTURE.md) | AS-IS vs. intended vs. future architecture, Mermaid diagrams | Architects, engineers, AI | Structural changes, service integration, data flow |
| [`PROJECT_CONTEXT.md`](PROJECT_CONTEXT.md) | Problem domain, objectives, non-goals, open product decisions | All roles | Clarifying *why* design choices exist or scope boundaries |
| [`REPOSITORY_MAP.md`](REPOSITORY_MAP.md) | Directory map, notebook cell & function inventory, change risks | Developers, AI | Locating code/configs without scanning the repo |
| [`CODING_STANDARDS.md`](CODING_STANDARDS.md) | Observed conventions vs. recommended future standards | Developers, AI | Writing or reviewing Python, notebooks, or Dockerfiles |
| [`DEVELOPMENT_WORKFLOW.md`](DEVELOPMENT_WORKFLOW.md) | Setup, generation, DB loading, Docker rebuilds, review cycle | Developers, AI | Running pipelines, iterating safely, debugging |
| [`CONTRIBUTING.md`](../CONTRIBUTING.md) | Scope control, compatibility rules, DoD, commit conventions | Contributors | Before opening edits or PRs |

### Layer 3 — Specialized Technical Specifications

| Document | Purpose | Primary Audience | When to Consult |
|---|---|---|---|
| [`CONFIGURATION.md`](CONFIGURATION.md) | Every `CONFIG` & `.env` key: declared vs. effective behavior | Data engineers, DevOps | Tuning population, overlaps, rates, or storage mode |
| [`DATA_MODEL.md`](DATA_MODEL.md) | Canonical entities, keys, cardinalities, lifecycles, ERD | Data engineers, ER researchers | Modeling relationships or adding new sources |
| [`DATA_CONTRACTS.md`](DATA_CONTRACTS.md) | Exact schemas for 12 CSVs, PostgreSQL, MongoDB, 4 HTTP APIs | Engineers, API consumers | Any schema, loader, or endpoint modification |
| [`DATA_DICTIONARY.md`](DATA_DICTIONARY.md) | Column-level reference for all 4 source and 8 GT CSVs | Data engineers, QA | Looking up field semantics, formats, or nullability |
| [`GROUND_TRUTH.md`](GROUND_TRUTH.md) | Identity model, 3-way Venn allocation, match grain, leakage rules | ER researchers, engineers | Changing linkage, match manifests, or benchmark eval |
| [`BUSINESS_RULES.md`](BUSINESS_RULES.md) | Vietnamese domain rules, verification status, discrepancies | Domain engineers, QA | Editing CCCD, address, BHXH/BHYT, vehicle, or camera logic |
| [`REFERENCE_DATA.md`](REFERENCE_DATA.md) | Inventory of all 18 files in `generator/data/reference/` | Data engineers | Updating or auditing reference catalogues |
| [`TESTING.md`](TESTING.md) | Inline assertions, historical pytest suite, E2E checks, gaps | QA, developers, AI | Validating changes or adding automated tests |
| [`REPRODUCIBILITY.md`](REPRODUCIBILITY.md) | Seed architecture, 9 RNG streams, nondeterminism bugs | Data engineers, researchers | Guaranteeing or debugging deterministic outputs |
| [`SECURITY_PRIVACY.md`](SECURITY_PRIVACY.md) | Synthetic-only policy, collision/contactability risks, auth gaps | Security reviewers, DevOps | Auditing credentials, API auth, or data sharing |

### Layer 4 — Project Evolution, Operations & Decisions

| Document | Purpose | Primary Audience | When to Consult |
|---|---|---|---|
| [`PROJECT_STATUS.md`](PROJECT_STATUS.md) | Evidence-based feature status matrix at commit `fad9168` | PM, engineers, AI | Checking what is built vs. partial vs. missing |
| [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md) | Actionable bug, config-drift, and tech-debt register (`ISS-*`) | Developers, QA, AI | Triaging bugs or prioritizing fixes |
| [`ROADMAP.md`](ROADMAP.md) | Incremental P0–P3 engineering milestones & open decisions | Project owner, architects | Planning upcoming sprints or tasks |
| [`CHANGELOG.md`](../CHANGELOG.md) | Git-verified repository evolution | All roles | Reviewing past commits and breaking changes |
| [`GLOSSARY.md`](GLOSSARY.md) | Shared technical and Vietnamese domain vocabulary | All roles | Resolving ambiguous domain or ER terms |
| [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) | Observed and foreseeable failures with safe recovery steps | Operators, developers | Debugging runtime, Docker, loader, or CSV errors |
| [`adr/README.md`](adr/README.md) | Index of Architecture Decision Records + template | Architects, AI | Recording or reviewing key design decisions |

---

## 2. Role- and Task-Based Reading Paths

- **New AI Coding Agent:** `AGENTS.md` → `AI_HANDOFF.md` → `REPOSITORY_MAP.md` → task-specific Layer 3 doc.
- **New Human Developer:** `README.md` → `PROJECT_CONTEXT.md` → `ARCHITECTURE.md` → `DEVELOPMENT_WORKFLOW.md` → `CODING_STANDARDS.md`.
- **Data Engineer:** `DATA_MODEL.md` → `DATA_CONTRACTS.md` → `DATA_DICTIONARY.md` → `CONFIGURATION.md` → `REFERENCE_DATA.md`.
- **Software Architect:** `ARCHITECTURE.md` → `adr/README.md` → `KNOWN_ISSUES.md` → `ROADMAP.md`.
- **QA / Tester:** `TESTING.md` → `BUSINESS_RULES.md` → `DATA_CONTRACTS.md` → `TROUBLESHOOTING.md`.
- **Entity Resolution / Benchmark Researcher:** `PROJECT_CONTEXT.md` → `GROUND_TRUTH.md` → `DATA_MODEL.md` → `REPRODUCIBILITY.md` → `SECURITY_PRIVACY.md`.
- **Fixing a Bug:** `KNOWN_ISSUES.md` → `REPOSITORY_MAP.md` → `TESTING.md` → `TROUBLESHOOTING.md`.
- **Adding a Data Source:** `ARCHITECTURE.md` → `DATA_MODEL.md` → `GROUND_TRUTH.md` → `DATA_CONTRACTS.md` → `CONFIGURATION.md`.
- **Modifying Configuration:** `CONFIGURATION.md` → `REPRODUCIBILITY.md` → `TESTING.md`.
