-- ============================================================
-- File: database/out_init/004_vehicle.sql
-- Purpose: Independent OUT receiver batch-snapshot table for Vehicle CSV batches
-- Snapshot uniqueness: (batch_id, plate_number) — preserves historical batch snapshots
--                      without merging across separate batches.
-- Receiver metadata separated from the 28 source columns; zero GT columns.
-- ============================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.out_vehicle_registrations (
    -- Receiver batch metadata
    batch_id                       UUID NOT NULL,
    out_received_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- 28 verified Vehicle Registration source columns
    plate_number                   TEXT NOT NULL,
    plate_color                    TEXT NOT NULL,
    vehicle_color                  TEXT NOT NULL,
    owner_document_number          TEXT NOT NULL,
    owner_document_issue_date      DATE NOT NULL,
    owner_document_issue_place     TEXT NOT NULL,
    registered_owner_name          TEXT NOT NULL,
    registered_owner_dob           DATE NOT NULL,
    registered_owner_gender        TEXT NOT NULL,
    plate_registration_date        DATE NOT NULL,
    registration_fee_payment_place TEXT NOT NULL,
    owner_address                  TEXT NOT NULL,
    residence_commune_old          TEXT NOT NULL,
    residence_district_old         TEXT NOT NULL,
    residence_province_old         TEXT NOT NULL,
    residence_commune_new          TEXT NOT NULL,
    residence_province_new         TEXT NOT NULL,
    residence_address_old          TEXT NOT NULL,
    residence_address_new          TEXT NOT NULL,
    created_at                     TIMESTAMPTZ NOT NULL,
    source_updated_at              TIMESTAMPTZ NOT NULL,
    contact_phone                  TEXT NOT NULL,
    contact_email                  TEXT NOT NULL,
    vehicle_type                   TEXT NOT NULL,
    manufacture_year               INTEGER NOT NULL,
    vehicle_model                  TEXT NOT NULL,
    vin_token                      TEXT NOT NULL,
    engine_token                   TEXT NOT NULL,

    CONSTRAINT out_vehicle_registrations_pkey
        PRIMARY KEY (batch_id, plate_number)
);

CREATE INDEX IF NOT EXISTS idx_out_vehicle_registrations_plate
ON public.out_vehicle_registrations (plate_number);

CREATE INDEX IF NOT EXISTS idx_out_vehicle_registrations_owner_doc
ON public.out_vehicle_registrations (owner_document_number);

COMMIT;
