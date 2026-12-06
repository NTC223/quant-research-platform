BEGIN;

SET search_path = research, pool, auth, community, public;

ALTER TABLE IF EXISTS research.pool_alpha_stop_params
    ADD COLUMN IF NOT EXISTS left_on DATE,
    ADD COLUMN IF NOT EXISTS left_reason JSONB;

UPDATE research.pool_alpha_stop_params sp
SET
    left_on = (als.retired_at AT TIME ZONE 'America/New_York')::date,
    left_reason = als.retire_reason
FROM research.alpha_legacy_state als
WHERE als.alpha_id = sp.alpha_id;

ALTER TABLE IF EXISTS research.pool_alpha_stop_params SET SCHEMA pool;
ALTER TABLE IF EXISTS pool.pool_alpha_stop_params RENAME TO member;

CREATE OR REPLACE VIEW research.alpha_state AS
WITH latest_sub AS (
    SELECT DISTINCT ON (alpha_id)
        id,
        alpha_id,
        stage,
        verdict,
        submitted_at,
        decided_at,
        updated_at
    FROM research.alpha_submission
    ORDER BY alpha_id, id DESC
),
manual_run AS (
    SELECT
        alpha_id,
        MAX(COALESCE(ended_at, created_at)) AS simulated_at
    FROM research.alpha_runs
    WHERE trigger_type = 'manual' AND status = 'success'
    GROUP BY alpha_id
)
SELECT
    a.id AS alpha_id,
    CASE
        WHEN m.alpha_id IS NOT NULL AND m.left_on IS NULL THEN 'live'
        WHEN sub.stage = 'os' AND sub.verdict IS NULL THEN 'os_testing'
        WHEN sub.stage = 'is' AND sub.verdict IS NULL THEN 'submitted'
        WHEN sub.verdict = 'rejected' THEN 'rejected'
        WHEN m.alpha_id IS NOT NULL AND m.left_on IS NOT NULL THEN 'decommissioned'
        WHEN mr.alpha_id IS NOT NULL THEN 'simulated'
        ELSE 'draft'
    END AS state,
    CASE
        WHEN m.alpha_id IS NOT NULL AND m.left_on IS NULL THEN
            COALESCE(m.frozen_at, m.admitted_on::timestamptz, sub.decided_at, sub.submitted_at, a.created_at)
        WHEN sub.stage = 'os' AND sub.verdict IS NULL THEN
            COALESCE(sub.updated_at, sub.submitted_at)
        WHEN sub.stage = 'is' AND sub.verdict IS NULL THEN
            sub.submitted_at
        WHEN sub.verdict = 'rejected' THEN
            COALESCE(sub.decided_at, sub.updated_at, sub.submitted_at)
        WHEN m.alpha_id IS NOT NULL AND m.left_on IS NOT NULL THEN
            COALESCE(m.left_on::timestamptz, sub.decided_at, sub.updated_at)
        WHEN mr.alpha_id IS NOT NULL THEN
            mr.simulated_at
        ELSE
            a.created_at
    END AS since,
    sub.id AS last_submission_id
FROM research.alpha a
LEFT JOIN latest_sub sub ON sub.alpha_id = a.id
LEFT JOIN pool.member m ON m.alpha_id = a.id
LEFT JOIN manual_run mr ON mr.alpha_id = a.id;

DROP TABLE IF EXISTS research.alpha_legacy_state;

COMMIT;
