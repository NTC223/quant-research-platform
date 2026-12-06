BEGIN;

ALTER TABLE research.alpha_runs
    ADD COLUMN IF NOT EXISTS source_snapshot_ids JSONB,
    ADD COLUMN IF NOT EXISTS data_build_id TEXT,
    ADD COLUMN IF NOT EXISTS dsl_version TEXT,
    ADD COLUMN IF NOT EXISTS operator_registry_version TEXT,
    ADD COLUMN IF NOT EXISTS catalog_version TEXT,
    ADD COLUMN IF NOT EXISTS anchor_date DATE,
    ADD COLUMN IF NOT EXISTS is_start_date DATE,
    ADD COLUMN IF NOT EXISTS is_end_date DATE,
    ADD COLUMN IF NOT EXISTS test_start_date DATE,
    ADD COLUMN IF NOT EXISTS settings_resolved JSONB;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'research' AND table_name = 'backtest_info'
    ) THEN
        UPDATE research.alpha_runs r
        SET
            source_snapshot_ids = COALESCE(r.source_snapshot_ids, bi.source_snapshot_ids),
            data_build_id = COALESCE(r.data_build_id, bi.data_build_id),
            dsl_version = COALESCE(r.dsl_version, bi.dsl_version),
            operator_registry_version = COALESCE(r.operator_registry_version, bi.operator_registry_version),
            catalog_version = COALESCE(r.catalog_version, bi.catalog_version),
            anchor_date = COALESCE(r.anchor_date, bi.anchor_date),
            is_start_date = COALESCE(r.is_start_date, bi.is_start_date),
            is_end_date = COALESCE(r.is_end_date, bi.is_end_date),
            test_start_date = COALESCE(r.test_start_date, bi.test_start_date),
            settings_resolved = COALESCE(r.settings_resolved, bi.settings_resolved)
        FROM research.backtest_info bi
        WHERE r.id = bi.run_id;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS research.run_result (
    run_id               BIGINT PRIMARY KEY REFERENCES research.alpha_runs(id) ON DELETE CASCADE,
    sharpe               NUMERIC,
    margin               NUMERIC,
    mdd                  NUMERIC,
    hitrate              NUMERIC,
    returns              NUMERIC,
    volatility           NUMERIC,
    turnover             NUMERIC,
    daily_returns        JSONB,
    positions            JSONB,
    fitness              NUMERIC,
    subuniverse_sharpe   NUMERIC,
    train_test_metrics   JSONB,
    yearly_metrics       JSONB,
    weight_distribution  JSONB,
    is_gate              JSONB,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'research' AND table_name = 'backtest_info'
    ) THEN
        INSERT INTO research.run_result (
            run_id, sharpe, margin, mdd, hitrate, returns, volatility,
            turnover, daily_returns, positions, fitness, subuniverse_sharpe,
            train_test_metrics, yearly_metrics, weight_distribution,
            is_gate, created_at
        )
        SELECT
            run_id, sharpe, margin, mdd, hitrate, returns, volatility,
            turnover, daily_returns, positions, fitness, subuniverse_sharpe,
            train_test_metrics, yearly_metrics, weight_distribution,
            is_gate, created_at
        FROM research.backtest_info
        ON CONFLICT (run_id) DO NOTHING;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS research.self_correlation_check (
    id                   BIGSERIAL PRIMARY KEY,
    run_id               BIGINT NOT NULL REFERENCES research.alpha_runs(id) ON DELETE CASCADE,
    request_id           UUID NOT NULL UNIQUE,
    checked_at           TIMESTAMPTZ NOT NULL,
    max_corr             FLOAT8,
    min_corr             FLOAT8,
    against_alpha_id     BIGINT REFERENCES research.alpha(id) ON DELETE SET NULL,
    correlated_alphas    JSONB,
    passed               BOOLEAN,
    error                TEXT
);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'research' AND table_name = 'backtest_info'
    ) THEN
        INSERT INTO research.self_correlation_check (
            run_id, request_id, checked_at, max_corr, min_corr,
            against_alpha_id, correlated_alphas, passed, error
        )
        SELECT
            bi.run_id,
            COALESCE(
                CASE WHEN bi.self_correlation_request_id ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
                     THEN bi.self_correlation_request_id::uuid
                     ELSE NULL END,
                gen_random_uuid()
            ) AS request_id,
            COALESCE(bi.self_correlation_checked_at, bi.created_at, NOW()) AS checked_at,
            bi.self_correlation_max::float8 AS max_corr,
            bi.self_correlation_min::float8 AS min_corr,
            bi.self_correlation_against_alpha_id AS against_alpha_id,
            bi.self_correlation_correlated_alphas AS correlated_alphas,
            bi.self_correlation_passed AS passed,
            bi.self_correlation_error AS error
        FROM research.backtest_info bi
        WHERE bi.self_correlation_passed IS NOT NULL
           OR bi.self_correlation_max IS NOT NULL
           OR bi.self_correlation_min IS NOT NULL
           OR bi.self_correlation_against_alpha_id IS NOT NULL
           OR bi.self_correlation_correlated_alphas IS NOT NULL
           OR bi.self_correlation_error IS NOT NULL
           OR bi.self_correlation_checked_at IS NOT NULL
        ON CONFLICT (request_id) DO NOTHING;
    END IF;
END $$;

DROP INDEX IF EXISTS research.idx_backtest_info_gate_pass;
CREATE INDEX IF NOT EXISTS idx_self_correlation_check_run_id
    ON research.self_correlation_check (run_id, checked_at DESC);

DROP TABLE IF EXISTS research.backtest_info CASCADE;

COMMIT;
