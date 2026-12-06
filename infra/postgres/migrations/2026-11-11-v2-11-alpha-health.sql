BEGIN;

ALTER TABLE research.alpha_health
    ADD COLUMN IF NOT EXISTS cpu_seconds  NUMERIC(12,2),
    ADD COLUMN IF NOT EXISTS wall_seconds NUMERIC(12,2),
    ADD COLUMN IF NOT EXISTS worker_id    TEXT,
    ADD COLUMN IF NOT EXISTS outcome      TEXT;

DELETE FROM research.alpha_health h
 USING research.alpha_health newer
 WHERE h.run_id = newer.run_id
   AND (h.recorded_at, h.id) < (newer.recorded_at, newer.id);

ALTER TABLE research.alpha_health
    ADD CONSTRAINT alpha_health_outcome_check
        CHECK (outcome IN ('success', 'failed', 'oom', 'timeout', 'cancelled')),
    ADD CONSTRAINT alpha_health_run_id_key UNIQUE (run_id);

COMMIT;
