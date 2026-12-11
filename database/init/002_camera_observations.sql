-- ============================================================
-- File: database/init/002_camera_observations.sql
-- Purpose: Initialize the AI Camera / ANPR observations source schema
-- Source: output/sources/src_camera_observation.csv
-- Verified against: database/loaders/load_camera_observation.ipynb
-- PostgreSQL: 17
-- Note: Canonical source schema and all approved secondary indexes
--       (including legacy v1, Camera Publisher checkpoint, and v2 query
--       indexes previously stored in database/migrations/002_camera_query_indexes.sql)
--       are consolidated here in one idempotent transaction.
-- ============================================================

BEGIN;

-- ============================================================
-- 1. CREATE SOURCE TABLE (21 VERIFIED SOURCE COLUMNS)
-- ============================================================

CREATE TABLE IF NOT EXISTS public.camera_observations (

    observation_id          TEXT NOT NULL,
    camera_id               TEXT,
    location_code           TEXT,
    camera_name             TEXT,
    road_name               TEXT,
    province_name           TEXT,
    latitude                DOUBLE PRECISION,
    longitude               DOUBLE PRECISION,
    observed_at             TIMESTAMPTZ,
    detected_plate_number   TEXT,
    detected_plate_color    TEXT,
    detected_vehicle_type   TEXT,
    confidence_score        DOUBLE PRECISION,
    speed_kph               DOUBLE PRECISION,
    lane_number             INTEGER,
    image_snapshot_path     TEXT,
    observation_direction   TEXT,
    camera_location_address TEXT,
    camera_managing_agency  TEXT,
    source_updated_at       TIMESTAMPTZ,
    plate_crop_image_path   TEXT,

    CONSTRAINT camera_observations_pkey
        PRIMARY KEY (observation_id)
);

-- ============================================================
-- 2. INDEX FOR CAMERA ID + TIME-RANGE QUERIES (LEGACY V1 & V2)
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_camera_observations_camera_observed
ON public.camera_observations (
    camera_id,
    observed_at DESC,
    observation_id ASC
);

-- ============================================================
-- 3. INDEX FOR CAMERA PUBLISHER CHECKPOINT STREAMING
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_camera_observations_source_updated
ON public.camera_observations (
    source_updated_at ASC,
    observation_id ASC
);

-- ============================================================
-- 4. INDEX FOR ROAD NAME + TIME-RANGE QUERIES (CAMERA API V2)
-- ============================================================
-- Supports road_name-only, road_name + observed_at time-range filtering,
-- deterministic pagination (ORDER BY observed_at DESC, observation_id ASC),
-- and Index Only Scan for COUNT(*) with road_name predicates.

CREATE INDEX IF NOT EXISTS idx_camera_observations_road_observed
ON public.camera_observations (
    road_name,
    observed_at DESC,
    observation_id ASC
);

-- ============================================================
-- 5. INDEX FOR GLOBAL TIME-RANGE QUERIES (CAMERA API V2)
-- ============================================================
-- Supports observed_at time-range-only queries, deterministic pagination
-- without Sort nodes, and Index Only Scan for COUNT(*) over observed_at ranges.

CREATE INDEX IF NOT EXISTS idx_camera_observations_observed
ON public.camera_observations (
    observed_at DESC,
    observation_id ASC
);

-- ============================================================
-- 6. TABLE AND COLUMN DOCUMENTATION
-- ============================================================

COMMENT ON TABLE public.camera_observations IS
'Synthetic AI traffic camera / ANPR source observations. Zero Ground Truth columns.';

COMMENT ON COLUMN public.camera_observations.observation_id IS
'Unique synthetic camera observation identifier (primary key).';

COMMENT ON COLUMN public.camera_observations.observed_at IS
'Event observation timestamp stored as TIMESTAMPTZ (UTC instant).';

COMMENT ON COLUMN public.camera_observations.source_updated_at IS
'Source record update timestamp stored as TIMESTAMPTZ, used by Camera Publisher checkpoints.';

COMMENT ON COLUMN public.camera_observations.road_name IS
'Vietnamese road name string (not a numeric road_id).';

COMMIT;
