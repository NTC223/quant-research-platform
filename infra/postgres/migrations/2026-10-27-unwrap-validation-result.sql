BEGIN;

UPDATE research.alpha_runs
SET validation_result = (validation_result #>> '{}')::jsonb
WHERE jsonb_typeof(validation_result) = 'string';

COMMIT;
