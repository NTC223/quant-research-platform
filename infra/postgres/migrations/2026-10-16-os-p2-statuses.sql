BEGIN;

UPDATE research.alphas_version
SET status = 'decommissioned'
WHERE status = 'retired';

ALTER TABLE research.alphas_version
    DROP CONSTRAINT IF EXISTS alphas_version_status_check;

ALTER TABLE research.alphas_version
    ADD CONSTRAINT alphas_version_status_check
        CHECK (status IN ('draft', 'simulated', 'submitted', 'os_testing', 'live', 'rejected', 'decommissioned'));

COMMIT;
