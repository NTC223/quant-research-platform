BEGIN;

DROP TABLE IF EXISTS research.master_metrics CASCADE;
DROP TABLE IF EXISTS research.master_health CASCADE;
DROP TABLE IF EXISTS research.masters CASCADE;
DROP TABLE IF EXISTS research.artifact_health CASCADE;
DROP TABLE IF EXISTS research.artifacts_data CASCADE;
DROP TABLE IF EXISTS research.artifacts_version CASCADE;
DROP TABLE IF EXISTS research.artifacts CASCADE;
DROP TABLE IF EXISTS research.backtest_pos CASCADE;
DROP TABLE IF EXISTS research.pos_live CASCADE;

DROP INDEX IF EXISTS research.idx_alpha_runs_master_active;

ALTER TABLE research.alphas
    DROP COLUMN IF EXISTS master_id,
    DROP COLUMN IF EXISTS created_by,
    DROP COLUMN IF EXISTS updated_by;

ALTER TABLE research.alphas_version
    DROP COLUMN IF EXISTS symbol,
    DROP COLUMN IF EXISTS timeframe,
    DROP COLUMN IF EXISTS trading_asset,
    DROP COLUMN IF EXISTS class_name,
    DROP COLUMN IF EXISTS image,
    DROP COLUMN IF EXISTS files,
    DROP COLUMN IF EXISTS cost,
    DROP COLUMN IF EXISTS master_id,
    DROP COLUMN IF EXISTS time_to_start,
    DROP COLUMN IF EXISTS last_run_at,
    DROP COLUMN IF EXISTS created_by,
    DROP COLUMN IF EXISTS updated_by;

ALTER TABLE research.alpha_runs
    DROP COLUMN IF EXISTS master_id,
    DROP COLUMN IF EXISTS created_by,
    DROP COLUMN IF EXISTS updated_by;

ALTER TABLE research.backtest_info
    DROP COLUMN IF EXISTS created_by;

DROP TABLE IF EXISTS research.alpha_health CASCADE;
CREATE TABLE IF NOT EXISTS research.alpha_health (
    id            BIGSERIAL PRIMARY KEY,
    run_id        BIGINT NOT NULL REFERENCES research.alpha_runs(id) ON DELETE CASCADE,
    cpu_usage_pct NUMERIC(7,2),
    ram_usage_mb  NUMERIC(10,2),
    recorded_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_alpha_health_brin_recorded
    ON research.alpha_health USING BRIN (recorded_at) WITH (pages_per_range = 32);

CREATE INDEX IF NOT EXISTS idx_alpha_health_run_recorded
    ON research.alpha_health (run_id, recorded_at DESC);

COMMIT;
