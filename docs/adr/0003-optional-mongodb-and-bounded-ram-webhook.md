---
title: "ADR-0003: Optional MongoDB Profile, Bounded RAM FIFO Mode, and Explicit Replay"
status: accepted
last_verified: 2026-11-26
verified_commit: fad9168
---

# ADR-0003: Optional MongoDB Profile, Bounded RAM FIFO Mode, and Explicit Replay

## Status
**Accepted** (implemented and verified in commit `fad9168`, `CODE-VERIFIED`).

## Context
During local development and lightweight streaming tests, running MongoDB 8 continuously consumes unnecessary memory and disk. However, durable end-to-end persistence and deduplication require MongoDB, and transitioning between RAM and MongoDB must never destroy stored data or silently drop historical PostgreSQL events.

## Problem
1. Making `camera-webhook-api` hard-depend on `mongodb` prevented RAM-only execution.
2. Unbounded in-memory tracking would exhaust RAM at 1,000,000 observations.
3. Switching from RAM to MongoDB left historical events unpersisted because `camera-publisher` had already advanced its PostgreSQL checkpoint.

## Decision
1. Gate MongoDB behind Docker Compose `profiles: ["mongo"]` and remove `depends_on: mongodb` from `camera-webhook-api` (using a 30×2s startup ping retry in `mongo` mode).
2. Support two Webhook modes via `WEBHOOK_STORAGE_MODE`:
   - `memory` (default): Zero MongoDB access, bounded FIFO ID cache (`MEMORY_MAX_SEEN_IDS`, `1..1_000_000`, default `10000`), and `deque(maxlen=5)` recent payloads.
   - `mongo`: Durable persistence using `observation_id` as MongoDB `_id` (handling `BulkWriteError` code `11000` as idempotent duplicates).
3. Add an explicit, guarded `POST /publisher/replay` endpoint requiring `confirm: true`, verified data-source readiness, stopped publisher, and a live Webhook `/health` check confirming `storage == "mongodb"` before resetting the checkpoint to `NULL`.
4. Stop `mongodb` explicitly (`docker compose --profile mongo stop mongodb`) when switching Mongo → RAM so the `mongo_data` volume remains intact.

## Alternatives Considered
1. **Always-on MongoDB:** Higher resource footprint for quick local runs.
2. **Automatic checkpoint reset on Webhook mode switch:** Dangerous; could unexpectedly replay 1M records or overwrite operational progress without operator consent.
3. **Exporting RAM events into MongoDB on shutdown:** Impossible because RAM mode intentionally retains only 5 payloads and ≤10,000 IDs.

## Rationale
PostgreSQL (`public.camera_observations`) is the durable source of truth, and MongoDB `_id = observation_id` makes full replay safely idempotent.

## Consequences
- **Positive:** Lightweight RAM testing with bounded memory; durable MongoDB persistence on demand; safe zero-duplication backfill; zero volume destruction on mode switch.
- **Negative:** Subtle `.env` precedence pitfall if `WEBHOOK_STORAGE_MODE=memory` is left set when enabling `COMPOSE_PROFILES=mongo` (`ISS-014`).

## Trade-offs
In RAM mode, once seen IDs are evicted past `MEMORY_MAX_SEEN_IDS`, re-sent historical IDs are counted as new again and all RAM state is lost on container restart.

## Affected Components
- `docker-compose.yml`, `.env.example`
- `services/camera_webhook_api/main.py`
- `services/camera_publisher/main.py` (`POST /publisher/replay`, `check_data_source_readiness`)

## Validation
- Live E2E verification of RAM FIFO eviction (`MEMORY_MAX_SEEN_IDS=3`, 4 events → `evicted_ids=1`), Mongo restart persistence, and confirmed Replay deduplication.

## References
- [`ARCHITECTURE.md`](../../ARCHITECTURE.md), [`docs/CONFIGURATION.md`](../CONFIGURATION.md), [`docs/KNOWN_ISSUES.md`](../KNOWN_ISSUES.md) (`ISS-014`).
