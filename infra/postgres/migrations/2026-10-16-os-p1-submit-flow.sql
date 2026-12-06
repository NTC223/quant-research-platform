BEGIN;

ALTER TABLE research.alphas_version
    ADD COLUMN submitted_run_id BIGINT,
    ADD COLUMN submission_job_id UUID;

WITH latest_manual_success AS (
    SELECT DISTINCT ON (version_id)
        version_id,
        id AS run_id
    FROM research.alpha_runs
    WHERE trigger_type = 'manual'
      AND status = 'success'
    ORDER BY version_id, created_at DESC, id DESC
)
UPDATE research.alphas_version av
SET status = 'submitted',
    submitted_at = COALESCE(av.submitted_at, av.updated_at),
    submitted_run_id = lms.run_id,
    submission_job_id = gen_random_uuid()
FROM latest_manual_success lms
WHERE av.id = lms.version_id
  AND av.status IN ('validating', 'validated');

UPDATE research.alphas_version
SET status = 'simulated',
    submitted_at = NULL,
    submitted_run_id = NULL,
    submission_job_id = NULL
WHERE status IN ('validating', 'validated');

UPDATE research.alphas_version
SET submitted_at = NULL
WHERE submitted_run_id IS NULL AND submitted_at IS NOT NULL;

ALTER TABLE research.alphas_version
    ADD CONSTRAINT alphas_version_submitted_run_id_fkey
        FOREIGN KEY (submitted_run_id) REFERENCES research.alpha_runs(id) ON DELETE RESTRICT;

ALTER TABLE research.alphas_version
    ADD CONSTRAINT alphas_version_submission_job_id_key
        UNIQUE (submission_job_id);

ALTER TABLE research.alphas_version
    DROP CONSTRAINT IF EXISTS alphas_version_status_check;

ALTER TABLE research.alphas_version
    ADD CONSTRAINT alphas_version_status_check
        CHECK (status IN ('draft', 'simulated', 'submitted', 'live', 'retired', 'rejected'));

ALTER TABLE research.alphas_version
    ADD CONSTRAINT alphas_version_submit_triplet
        CHECK (
            (submitted_at IS NULL AND submitted_run_id IS NULL AND submission_job_id IS NULL)
            OR
            (submitted_at IS NOT NULL AND submitted_run_id IS NOT NULL AND submission_job_id IS NOT NULL)
        );

COMMIT;
