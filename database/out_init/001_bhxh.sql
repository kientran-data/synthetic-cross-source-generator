-- ============================================================
-- File: database/out_init/001_bhxh.sql
-- Purpose: Independent OUT receiver table for BHXH Query API exports
-- Source key: (insurance_number, insurance_start_date, employer_tax_token)
-- Receiver metadata separated from the 26 source columns; zero GT columns.
-- ============================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.out_social_insurance (
    -- 26 verified BHXH source columns
    insurance_start_date       DATE NOT NULL,
    medical_facility_code      TEXT NOT NULL,
    initial_care_facility      TEXT NOT NULL,
    insurance_agency_name      TEXT NOT NULL,
    full_name                  TEXT NOT NULL,
    date_of_birth              DATE NOT NULL,
    gender                     TEXT NOT NULL,
    insurance_number           TEXT NOT NULL,
    health_insurance_number    TEXT NOT NULL,
    ethnicity                  TEXT NOT NULL,
    residence_commune          TEXT NOT NULL,
    residence_province         TEXT NOT NULL,
    residence_commune_old      TEXT NOT NULL,
    residence_district_old     TEXT NOT NULL,
    residence_province_old     TEXT NOT NULL,
    residence_commune_new      TEXT NOT NULL,
    residence_province_new     TEXT NOT NULL,
    residence_address_old      TEXT NOT NULL,
    residence_address_new      TEXT NOT NULL,
    identity_document_number   TEXT NOT NULL,
    identity_document_type     TEXT NOT NULL,
    nationality                TEXT NOT NULL,
    insurance_salary           NUMERIC(12, 2) NOT NULL,
    occupation                 TEXT NOT NULL,
    employer_name              TEXT NOT NULL,
    employer_tax_token         TEXT NOT NULL,

    -- Receiver metadata (not part of source contract)
    out_source_run_id          UUID NOT NULL,
    out_received_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT out_social_insurance_pkey
        PRIMARY KEY (insurance_number, insurance_start_date, employer_tax_token)
);

CREATE INDEX IF NOT EXISTS idx_out_social_insurance_start_date
ON public.out_social_insurance (insurance_start_date DESC, insurance_number ASC);

CREATE INDEX IF NOT EXISTS idx_out_social_insurance_province
ON public.out_social_insurance (residence_province, insurance_start_date DESC);

COMMIT;
