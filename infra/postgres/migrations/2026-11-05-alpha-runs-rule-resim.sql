BEGIN;

ALTER TABLE research.alpha_runs
    ADD COLUMN IF NOT EXISTS rule_resim BOOLEAN NOT NULL DEFAULT false;

UPDATE research.alpha_runs
   SET rule_resim = true
 WHERE id BETWEEN 567 AND 583;

COMMIT;
