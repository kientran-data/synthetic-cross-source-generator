-- ============================================================
-- File: database/out_init/002_camera.sql
-- Purpose: Independent OUT receiver table for Camera Query API v2 exports
-- Source key: observation_id
-- Receiver metadata separated from the 21 source columns; zero GT columns.
-- ============================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.out_camera_observations (
    -- 21 verified Camera source columns
    observation_id          TEXT NOT NULL,
    camera_id               TEXT NOT NULL,
    location_code           TEXT NOT NULL,
    camera_name             TEXT NOT NULL,
    road_name               TEXT NOT NULL,
    province_name           TEXT NOT NULL,
    latitude                DOUBLE PRECISION NOT NULL,
    longitude               DOUBLE PRECISION NOT NULL,
    observed_at             TIMESTAMPTZ NOT NULL,
    detected_plate_number   TEXT NOT NULL,
    detected_plate_color    TEXT NOT NULL,
    detected_vehicle_type   TEXT NOT NULL,
    confidence_score        DOUBLE PRECISION NOT NULL,
    speed_kph               DOUBLE PRECISION NOT NULL,
    lane_number             INTEGER NOT NULL,
    image_snapshot_path     TEXT NOT NULL,
    observation_direction   TEXT NOT NULL,
    camera_location_address TEXT NOT NULL,
    camera_managing_agency  TEXT NOT NULL,
    source_updated_at       TIMESTAMPTZ NOT NULL,
    plate_crop_image_path   TEXT NOT NULL,

    -- Receiver metadata (not part of source contract)
    out_source_run_id       UUID NOT NULL,
    out_received_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT out_camera_observations_pkey
        PRIMARY KEY (observation_id)
);

CREATE INDEX IF NOT EXISTS idx_out_camera_observations_observed
ON public.out_camera_observations (observed_at DESC, observation_id ASC);

CREATE INDEX IF NOT EXISTS idx_out_camera_observations_road_observed
ON public.out_camera_observations (road_name, observed_at DESC, observation_id ASC);

COMMIT;
