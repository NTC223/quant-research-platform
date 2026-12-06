BEGIN;

CREATE TABLE IF NOT EXISTS research.pool_alpha_target (
    version_id        BIGINT NOT NULL REFERENCES research.alphas_version(id) ON DELETE CASCADE,
    session_date      DATE NOT NULL,
    holdings          JSONB NOT NULL,
    data_build_id     TEXT NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (version_id, session_date)
);

CREATE INDEX IF NOT EXISTS idx_pool_alpha_target_session_date
    ON research.pool_alpha_target (session_date);

COMMIT;
