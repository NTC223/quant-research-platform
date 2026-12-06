BEGIN;

ALTER TABLE research.alpha_runs
    ADD COLUMN IF NOT EXISTS portfolio_rule_version TEXT;

DO $$
DECLARE
    c_name text;
BEGIN
    SELECT conname INTO c_name
    FROM pg_constraint
    WHERE conrelid = 'research.alpha_runs'::regclass
      AND contype = 'c'
      AND pg_get_constraintdef(oid) LIKE '%trigger_type%';

    IF c_name IS NOT NULL THEN
        EXECUTE 'ALTER TABLE research.alpha_runs DROP CONSTRAINT ' || quote_ident(c_name);
    END IF;

    ALTER TABLE research.alpha_runs
        ADD CONSTRAINT alpha_runs_trigger_type_check
        CHECK (trigger_type IN ('manual', 'os_validation', 'rule_resim', 'schedule'));
END $$;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'research' AND table_name = 'alpha_runs' AND column_name = 'rule_resim'
    ) THEN
        UPDATE research.alpha_runs
        SET trigger_type = 'rule_resim'
        WHERE rule_resim = true;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'research' AND table_name = 'alpha_runs' AND column_name = 'settings_resolved'
    ) THEN
        UPDATE research.alpha_runs
        SET portfolio_rule_version = COALESCE(
            portfolio_rule_version,
            settings_resolved->>'portfolio_rule_version',
            CASE WHEN settings_resolved IS NOT NULL THEN '2' ELSE NULL END
        )
        WHERE portfolio_rule_version IS NULL;
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'research.alpha_runs'::regclass
          AND contype = 'u'
          AND pg_get_constraintdef(oid) LIKE '%id%alpha_id%'
    ) THEN
        ALTER TABLE research.alpha_runs ADD CONSTRAINT alpha_runs_id_alpha_id_key UNIQUE (id, alpha_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'research.alpha_runs'::regclass
          AND contype = 'u'
          AND pg_get_constraintdef(oid) LIKE '%job_id%'
    ) THEN
        ALTER TABLE research.alpha_runs ADD CONSTRAINT alpha_runs_job_id_key UNIQUE (job_id);
    END IF;
END $$;

ALTER TABLE research.alpha_runs
    DROP COLUMN IF EXISTS settings,
    DROP COLUMN IF EXISTS universe,
    DROP COLUMN IF EXISTS backtest_start_date,
    DROP COLUMN IF EXISTS backtest_end_date,
    DROP COLUMN IF EXISTS progress,
    DROP COLUMN IF EXISTS rule_resim,
    DROP COLUMN IF EXISTS is_start_date,
    DROP COLUMN IF EXISTS is_end_date,
    DROP COLUMN IF EXISTS test_start_date,
    DROP COLUMN IF EXISTS settings_resolved;

COMMIT;
