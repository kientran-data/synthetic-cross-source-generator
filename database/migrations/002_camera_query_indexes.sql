-- ============================================================
-- File: database/migrations/002_camera_query_indexes.sql
-- Purpose: Add secondary indexes supporting Camera Query API v2
--          road_name + time-range and observed_at time-range queries
-- Target Table: public.camera_observations
-- PostgreSQL: 17
-- Note: Standalone idempotent migration artifact. Do NOT execute
--       automatically from the API or apply to main DB without approval.
--       Preserves existing indexes:
--         - camera_observations_pkey (observation_id)
--         - idx_camera_observations_camera_observed (camera_id, observed_at DESC, observation_id ASC)
--         - idx_camera_observations_source_updated (source_updated_at ASC, observation_id ASC)
-- ============================================================

BEGIN;

-- Supports road_name-only, road_name + observed_at time-range filtering,
-- deterministic pagination (ORDER BY observed_at DESC, observation_id ASC),
-- and Index Only Scan for COUNT(*) with road_name predicates.
CREATE INDEX IF NOT EXISTS idx_camera_observations_road_observed
ON public.camera_observations (
    road_name,
    observed_at DESC,
    observation_id ASC
);

-- Supports observed_at time-range-only queries, deterministic pagination
-- without Sort nodes, and Index Only Scan for COUNT(*) over observed_at ranges.
CREATE INDEX IF NOT EXISTS idx_camera_observations_observed
ON public.camera_observations (
    observed_at DESC,
    observation_id ASC
);

COMMIT;
