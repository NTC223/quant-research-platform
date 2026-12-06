BEGIN;

CREATE TABLE IF NOT EXISTS research.pool_night_node (
    session_d        DATE NOT NULL,
    node_id          TEXT NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ('waiting', 'computed', 'failed', 'not_run')),
    waiting_on       JSONB NOT NULL DEFAULT '{}'::jsonb,
    error            TEXT,
    run_no           INT NOT NULL,
    batch_no         INT,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_d, node_id)
);

CREATE INDEX IF NOT EXISTS idx_pool_night_node_state
    ON research.pool_night_node (session_d, state);

ALTER TABLE research.pool_night_batch ADD COLUMN IF NOT EXISTS error TEXT;

COMMIT;
