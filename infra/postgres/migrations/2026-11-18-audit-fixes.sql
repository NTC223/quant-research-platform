BEGIN;

ALTER TABLE research.alpha_submission
    ADD COLUMN IF NOT EXISTS os_deferred_since TIMESTAMPTZ NULL;

CREATE TABLE IF NOT EXISTS pool.stop_param_history (
    alpha_id          BIGINT NOT NULL REFERENCES pool.member(alpha_id),
    superseded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    mu                DOUBLE PRECISION,
    sigma             DOUBLE PRECISION,
    tuw_alpha         DOUBLE PRECISION,
    beta              DOUBLE PRECISION,
    mu0               DOUBLE PRECISION,
    sigma0            DOUBLE PRECISION,
    delta             DOUBLE PRECISION,
    h                 DOUBLE PRECISION,
    use_residual      BOOLEAN,
    frozen_at         TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (alpha_id, superseded_at)
);

CREATE TABLE IF NOT EXISTS pool.mega_alpha_input (
    trade_date        DATE NOT NULL REFERENCES pool.mega_alpha_run(trade_date) ON DELETE CASCADE,
    alpha_id          BIGINT NOT NULL REFERENCES research.alpha(id),
    os_run_id         BIGINT REFERENCES research.alpha_runs(id),
    PRIMARY KEY (trade_date, alpha_id)
);

ALTER TABLE pool.alpha_target
    ALTER COLUMN weight TYPE DOUBLE PRECISION USING weight::double precision;

ALTER TABLE pool.alpha_ranking
    ALTER COLUMN rank_score TYPE DOUBLE PRECISION USING rank_score::double precision;

COMMIT;
