-- ============================================================
-- File: database/out_init/003_telecom.sql
-- Purpose: Independent OUT receiver batch-snapshot table for Telecom CSV batches
-- Snapshot uniqueness: (batch_id, sub_id) — preserves historical batch snapshots
--                      without merging across separate batches.
-- Receiver metadata separated from the 32 source columns; zero GT columns.
-- ============================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.out_telecom_customers (
    -- Receiver batch metadata
    batch_id                   UUID NOT NULL,
    out_received_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- 32 verified Telecom source columns (document_expiry_date is nullable)
    msisdn                     TEXT NOT NULL,
    telco_operator             TEXT NOT NULL,
    identity_document_number   TEXT NOT NULL,
    document_issue_date        DATE NOT NULL,
    document_issue_place       TEXT NOT NULL,
    document_expiry_date       DATE,
    residence_address          TEXT NOT NULL,
    customer_id                TEXT NOT NULL,
    full_name                  TEXT NOT NULL,
    date_of_birth              DATE NOT NULL,
    gender                     TEXT NOT NULL,
    nationality                TEXT NOT NULL,
    contract_id                TEXT NOT NULL,
    sub_id                     TEXT NOT NULL,
    email                      TEXT NOT NULL,
    sim_serial                 TEXT NOT NULL,
    imsi                       TEXT NOT NULL,
    plan_code                  TEXT NOT NULL,
    sim_activated_at           TIMESTAMPTZ NOT NULL,
    plan_type                  TEXT NOT NULL,
    interests                  TEXT NOT NULL,
    occupation                 TEXT NOT NULL,
    billing_address            TEXT NOT NULL,
    residence_commune          TEXT NOT NULL,
    residence_province         TEXT NOT NULL,
    residence_commune_old      TEXT NOT NULL,
    residence_district_old     TEXT NOT NULL,
    residence_province_old     TEXT NOT NULL,
    residence_commune_new      TEXT NOT NULL,
    residence_province_new     TEXT NOT NULL,
    residence_address_old      TEXT NOT NULL,
    residence_address_new      TEXT NOT NULL,

    CONSTRAINT out_telecom_customers_pkey
        PRIMARY KEY (batch_id, sub_id)
);

CREATE INDEX IF NOT EXISTS idx_out_telecom_customers_sub_id
ON public.out_telecom_customers (sub_id);

CREATE INDEX IF NOT EXISTS idx_out_telecom_customers_msisdn
ON public.out_telecom_customers (msisdn);

COMMIT;
