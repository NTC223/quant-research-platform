BEGIN;

ALTER TABLE research.pool_night ADD COLUMN IF NOT EXISTS skipped_alphas JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE research.pool_night_batch ADD COLUMN IF NOT EXISTS tail_rows JSONB NOT NULL DEFAULT '{}'::jsonb;

COMMIT;
