
-- ============================================================
-- File: database/init/001_social_insurance.sql
-- Purpose: Initialize the social insurance source schema
-- Source: output/sources/src_social_insurance.csv
-- PostgreSQL: 17
-- ============================================================

BEGIN;

-- ============================================================
-- 1. CREATE SOURCE TABLE
-- ============================================================

CREATE TABLE IF NOT EXISTS public.social_insurance (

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

    CONSTRAINT social_insurance_pkey
        PRIMARY KEY (
            insurance_number,
            insurance_start_date,
            employer_tax_token
        )
);

-- ============================================================
-- 2. INDEX FOR TIME-RANGE QUERIES
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_social_insurance_start_date
ON public.social_insurance (
    insurance_start_date DESC,
    insurance_number ASC,
    employer_tax_token ASC
);

-- ============================================================
-- 3. INDEX FOR PROVINCE AND TIME-RANGE QUERIES
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_social_insurance_province_date
ON public.social_insurance (
    residence_province,
    insurance_start_date DESC,
    insurance_number ASC,
    employer_tax_token ASC
);

-- ============================================================
-- 4. TABLE AND COLUMN DOCUMENTATION
-- ============================================================

COMMENT ON TABLE public.social_insurance IS
'Synthetic social insurance source records. One row represents one insurance participation episode.';

COMMENT ON COLUMN public.social_insurance.insurance_start_date IS
'Start date of the insurance participation episode, not the source update timestamp.';

COMMENT ON COLUMN public.social_insurance.insurance_number IS
'Social insurance identifier. May appear in multiple participation episodes.';

COMMENT ON COLUMN public.social_insurance.residence_province IS
'Province of residence using the current administrative geography.';

COMMENT ON COLUMN public.social_insurance.insurance_salary IS
'Insurance contribution salary in VND.';

COMMIT;
