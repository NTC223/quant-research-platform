BEGIN;

CREATE TABLE IF NOT EXISTS research.mega_alpha_run (
    run_date          DATE PRIMARY KEY,
    data_build_id     TEXT NOT NULL,
    method            TEXT NOT NULL,
    n_alphas          INT NOT NULL,
    m_window          INT NOT NULL,
    filled_zero_days  INT NOT NULL,
    params            JSONB NOT NULL,
    held              BOOLEAN NOT NULL DEFAULT false,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS research.mega_alpha_target (
    run_date          DATE NOT NULL,
    security_id       TEXT NOT NULL,
    target_dollar     NUMERIC(20,4) NOT NULL,
    order_dollar      NUMERIC(20,4) NOT NULL,
    PRIMARY KEY (run_date, security_id)
);

CREATE TABLE IF NOT EXISTS research.mega_alpha_tracking (
    run_date          DATE PRIMARY KEY,
    daily_pnl         NUMERIC(20,8),
    cumulative_pnl    NUMERIC(20,8),
    daily_return      NUMERIC(20,12),
    gross             NUMERIC(20,4),
    turnover          NUMERIC(10,6)
);

CREATE TABLE IF NOT EXISTS research.pool_alpha_stop_params (
    version_id        BIGINT PRIMARY KEY REFERENCES research.alphas_version(id) ON DELETE CASCADE,
    mu                DOUBLE PRECISION,
    sigma             DOUBLE PRECISION,
    tuw_alpha         DOUBLE PRECISION,
    beta              DOUBLE PRECISION,
    mu0               DOUBLE PRECISION,
    sigma0            DOUBLE PRECISION,
    delta             DOUBLE PRECISION,
    h                 DOUBLE PRECISION,
    use_residual      BOOLEAN,
    admitted_on       DATE NOT NULL,
    frozen_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS research.pool_alpha_cusum (
    version_id        BIGINT NOT NULL REFERENCES research.alphas_version(id) ON DELETE CASCADE,
    run_date          DATE NOT NULL,
    s                 DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (version_id, run_date)
);

ALTER TABLE research.challenge_points ALTER COLUMN version_id DROP NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS challenge_points_daily_uq
    ON research.challenge_points (user_id, et_date)
    WHERE formula_version = 'p3-v2';

COMMIT;
