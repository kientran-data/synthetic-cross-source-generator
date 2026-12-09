-- ============================================================
-- File: database/out_init/005_processing_metadata.sql
-- Purpose: Receiver-side processing audit tables for query exports and batch imports
-- Never stores credentials or raw exception messages.
-- ============================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.out_processing_runs (
    run_id          UUID NOT NULL,
    dataset         TEXT NOT NULL,
    source_type     TEXT NOT NULL,
    started_at      TIMESTAMPTZ NOT NULL,
    completed_at    TIMESTAMPTZ,
    record_count    BIGINT NOT NULL DEFAULT 0,
    inserted_count  BIGINT NOT NULL DEFAULT 0,
    skipped_count   BIGINT NOT NULL DEFAULT 0,
    status          TEXT NOT NULL,
    error_code      TEXT,

    CONSTRAINT out_processing_runs_pkey
        PRIMARY KEY (run_id)
);

CREATE TABLE IF NOT EXISTS public.out_processed_batches (
    dataset         TEXT NOT NULL,
    batch_id        UUID NOT NULL,
    sha256          TEXT NOT NULL,
    size_bytes      BIGINT NOT NULL,
    row_count       BIGINT NOT NULL,
    processed_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT out_processed_batches_pkey
        PRIMARY KEY (dataset, batch_id)
);

COMMIT;
