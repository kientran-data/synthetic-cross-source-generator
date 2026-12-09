BEGIN;

-- Display current checkpoint before migration.
SELECT
    target_url,
    status,
    cursor_updated_at,
    cursor_observation_id,
    sent_count,
    failure_count
FROM public.camera_publisher_state
WHERE id = 1;


DO $$
DECLARE

    old_url TEXT;
    old_status TEXT;
    old_sent_count BIGINT;

    new_url CONSTANT TEXT :=
        'http://proxy-nginx:8003/api/camera/events';

BEGIN

    SELECT
        target_url,
        status,
        sent_count
    INTO STRICT
        old_url,
        old_status,
        old_sent_count
    FROM public.camera_publisher_state
    WHERE id = 1
    FOR UPDATE;

    -- Publisher must not be running.
    IF old_status = 'running' THEN

        RAISE EXCEPTION
            'Stop Publisher before migrating target';

    END IF;

    -- Prevent migrating an unexpected destination.
    IF old_url IS NOT NULL AND old_url NOT IN (
        'http://camera-webhook-api:8080/api/camera/events',
        new_url
    ) THEN

        RAISE EXCEPTION
            'Unexpected old target URL. Verify destination first';

    END IF;

    IF old_url IS NULL AND old_sent_count > 0 THEN

        RAISE EXCEPTION
            'Checkpoint exists but old target is missing';

    END IF;

    -- Change route, not checkpoint.
    UPDATE public.camera_publisher_state
    SET
        target_url = new_url,
        epoch = epoch + 1,
        modified_at = NOW()
    WHERE id = 1
      AND target_url IS DISTINCT FROM new_url;

END $$;


-- Display checkpoint after migration.
SELECT
    target_url,
    status,
    cursor_updated_at,
    cursor_observation_id,
    sent_count,
    failure_count
FROM public.camera_publisher_state
WHERE id = 1;

COMMIT;