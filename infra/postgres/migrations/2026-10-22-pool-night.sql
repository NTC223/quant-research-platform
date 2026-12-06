BEGIN;

CREATE TABLE IF NOT EXISTS research.pool_night (
    session_d        DATE PRIMARY KEY,
    target           DATE NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ('open', 'finalizing', 'closed')),
    held             BOOLEAN NOT NULL DEFAULT false,
    held_reason      TEXT,
    alpha_ids        BIGINT[] NOT NULL,
    data_build_id    TEXT,
    partial_runs     INT NOT NULL DEFAULT 0,
    filled_fields    JSONB NOT NULL DEFAULT '{}'::jsonb,
    timings          JSONB NOT NULL DEFAULT '{}'::jsonb,
    finalized_late   BOOLEAN NOT NULL DEFAULT false,
    updated_at       TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS research.pool_night_batch (
    session_d        DATE NOT NULL,
    run_no           INT NOT NULL,
    batch_no         INT NOT NULL,
    build_id         TEXT NOT NULL,
    alpha_ids        BIGINT[] NOT NULL,
    node_ids         TEXT[] NOT NULL,
    est_ram_gb       DOUBLE PRECISION NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ('planned', 'done', 'failed', 'abandoned')),
    drafts_written   INT,
    finished_at      TIMESTAMPTZ,
    PRIMARY KEY (session_d, run_no, batch_no)
);

COMMIT;
