BEGIN;

SET search_path = research, pool, auth, community, public;

CREATE TABLE IF NOT EXISTS research.alpha_submission (
    id           BIGSERIAL PRIMARY KEY,
    alpha_id     BIGINT NOT NULL REFERENCES research.alpha(id),
    submitted_at TIMESTAMPTZ NOT NULL,
    job_id       UUID NOT NULL UNIQUE,
    is_run_id    BIGINT NOT NULL,
    os_run_id    BIGINT UNIQUE,
    stage        TEXT NOT NULL,
    verdict      TEXT,
    reason       JSONB,
    decided_at   TIMESTAMPTZ,
    last_error   TEXT,
    updated_at   TIMESTAMPTZ NOT NULL,
    CONSTRAINT alpha_submission_is_run_fk
        FOREIGN KEY (is_run_id, alpha_id) REFERENCES research.alpha_runs(id, alpha_id),
    CONSTRAINT alpha_submission_os_run_fk
        FOREIGN KEY (os_run_id, alpha_id) REFERENCES research.alpha_runs(id, alpha_id)
);

CREATE INDEX IF NOT EXISTS idx_alpha_submission_alpha_id
    ON research.alpha_submission (alpha_id, id DESC);

INSERT INTO research.alpha_submission (
    alpha_id,
    submitted_at,
    job_id,
    is_run_id,
    os_run_id,
    stage,
    verdict,
    reason,
    decided_at,
    last_error,
    updated_at
)
SELECT
    als.alpha_id,
    als.submitted_at,
    COALESCE(als.submission_job_id, gen_random_uuid()) AS job_id,
    als.submitted_run_id,
    os_run.id AS os_run_id,
    CASE
        WHEN als.status = 'submitted' THEN 'is'
        WHEN als.status = 'os_testing' THEN 'os'
        WHEN als.status = 'live' THEN 'pool'
        WHEN als.status = 'decommissioned' THEN
            CASE WHEN sp.alpha_id IS NOT NULL THEN 'pool' ELSE 'os' END
        WHEN als.status = 'rejected' THEN
            CASE
                WHEN val_res->>'stage' IN ('1', 'is') THEN 'is'
                WHEN val_res->>'stage' IN ('2', 'os') THEN 'os'
                WHEN val_res->>'stage' IN ('3', 'pool') THEN 'pool'
                WHEN os_run.id IS NOT NULL THEN 'os'
                ELSE 'is'
            END
        ELSE 'is'
    END AS stage,
    CASE
        WHEN als.status IN ('submitted', 'os_testing') THEN NULL
        WHEN als.status = 'live' THEN 'admitted'
        WHEN als.status = 'decommissioned' THEN
            CASE WHEN sp.alpha_id IS NOT NULL THEN 'admitted' ELSE 'rejected' END
        WHEN als.status = 'rejected' THEN 'rejected'
        ELSE NULL
    END AS verdict,
    CASE
        WHEN als.status = 'decommissioned' AND sp.alpha_id IS NULL THEN
            COALESCE(val_res, '{}'::jsonb) || jsonb_build_object('retire_reason', als.retire_reason)
        ELSE val_res
    END AS reason,
    CASE
        WHEN als.status = 'live' OR (als.status = 'decommissioned' AND sp.alpha_id IS NOT NULL) THEN
            COALESCE(sp.admitted_on::timestamptz, als.submitted_at)
        WHEN als.status = 'rejected' OR (als.status = 'decommissioned' AND sp.alpha_id IS NULL) THEN
            COALESCE(als.retired_at, os_run.ended_at, is_run.ended_at, als.submitted_at)
        ELSE NULL
    END AS decided_at,
    als.last_error,
    COALESCE(
        CASE
            WHEN als.status = 'live' OR (als.status = 'decommissioned' AND sp.alpha_id IS NOT NULL) THEN
                COALESCE(sp.admitted_on::timestamptz, als.submitted_at)
            WHEN als.status = 'rejected' OR (als.status = 'decommissioned' AND sp.alpha_id IS NULL) THEN
                COALESCE(als.retired_at, os_run.ended_at, is_run.ended_at, als.submitted_at)
            ELSE NULL
        END,
        als.submitted_at
    ) AS updated_at
FROM research.alpha_legacy_state als
JOIN research.alpha_runs is_run ON is_run.id = als.submitted_run_id
LEFT JOIN LATERAL (
    SELECT id, ended_at, validation_result
    FROM research.alpha_runs
    WHERE alpha_id = als.alpha_id AND trigger_type = 'os_validation'
    ORDER BY id DESC
    LIMIT 1
) os_run ON TRUE
LEFT JOIN LATERAL (
    SELECT COALESCE(os_run.validation_result, is_run.validation_result) AS val_res
) vr ON TRUE
LEFT JOIN pool_alpha_stop_params sp ON sp.alpha_id = als.alpha_id
WHERE als.submitted_at IS NOT NULL
ON CONFLICT (job_id) DO NOTHING;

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
        WHEN sp.alpha_id IS NOT NULL AND als.retired_at IS NULL THEN 'live'
        WHEN sub.stage = 'os' AND sub.verdict IS NULL THEN 'os_testing'
        WHEN sub.stage = 'is' AND sub.verdict IS NULL THEN 'submitted'
        WHEN sub.verdict = 'rejected' THEN 'rejected'
        WHEN sp.alpha_id IS NOT NULL AND als.retired_at IS NOT NULL THEN 'decommissioned'
        WHEN mr.alpha_id IS NOT NULL THEN 'simulated'
        ELSE 'draft'
    END AS state,
    CASE
        WHEN sp.alpha_id IS NOT NULL AND als.retired_at IS NULL THEN
            COALESCE(sp.frozen_at, sp.admitted_on::timestamptz, sub.decided_at, sub.submitted_at, a.created_at)
        WHEN sub.stage = 'os' AND sub.verdict IS NULL THEN
            COALESCE(sub.updated_at, sub.submitted_at)
        WHEN sub.stage = 'is' AND sub.verdict IS NULL THEN
            sub.submitted_at
        WHEN sub.verdict = 'rejected' THEN
            COALESCE(sub.decided_at, sub.updated_at, sub.submitted_at)
        WHEN sp.alpha_id IS NOT NULL AND als.retired_at IS NOT NULL THEN
            COALESCE(als.retired_at, sub.decided_at, sub.updated_at)
        WHEN mr.alpha_id IS NOT NULL THEN
            mr.simulated_at
        ELSE
            a.created_at
    END AS since,
    sub.id AS last_submission_id
FROM research.alpha a
LEFT JOIN latest_sub sub ON sub.alpha_id = a.id
LEFT JOIN pool_alpha_stop_params sp ON sp.alpha_id = a.id
LEFT JOIN research.alpha_legacy_state als ON als.alpha_id = a.id
LEFT JOIN manual_run mr ON mr.alpha_id = a.id;

DROP INDEX IF EXISTS research.idx_alpha_legacy_state_live;

ALTER TABLE research.alpha_legacy_state
    DROP CONSTRAINT IF EXISTS alpha_legacy_state_submitted_run_id_fkey,
    DROP CONSTRAINT IF EXISTS alpha_legacy_state_submit_triplet,
    DROP CONSTRAINT IF EXISTS alpha_legacy_state_status_check;

ALTER TABLE research.alpha_legacy_state
    DROP COLUMN IF EXISTS status,
    DROP COLUMN IF EXISTS submitted_at,
    DROP COLUMN IF EXISTS submitted_run_id,
    DROP COLUMN IF EXISTS submission_job_id,
    DROP COLUMN IF EXISTS type_alpha,
    DROP COLUMN IF EXISTS last_error;

ALTER TABLE research.alpha_runs
    DROP COLUMN IF EXISTS validation_result;

COMMIT;
