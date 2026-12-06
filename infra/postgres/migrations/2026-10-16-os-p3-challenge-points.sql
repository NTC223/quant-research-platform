BEGIN;

CREATE TABLE IF NOT EXISTS research.challenge_points (
    id              BIGSERIAL PRIMARY KEY,
    user_id         BIGINT NOT NULL REFERENCES research.users(id) ON DELETE RESTRICT,
    version_id      BIGINT NOT NULL UNIQUE REFERENCES research.alphas_version(id) ON DELETE RESTRICT,
    et_date         DATE NOT NULL,
    submitted_at    TIMESTAMPTZ NOT NULL,
    points_raw      NUMERIC(14,4) NOT NULL,
    points_awarded  INTEGER NOT NULL CHECK (points_awarded >= 0),
    formula_version TEXT NOT NULL,
    inputs          JSONB NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_challenge_points_user_date
    ON research.challenge_points (user_id, et_date);

CREATE OR REPLACE FUNCTION research.challenge_points_append_only_fn()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'challenge_points là append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS challenge_points_append_only ON research.challenge_points;
CREATE TRIGGER challenge_points_append_only
    BEFORE UPDATE OR DELETE ON research.challenge_points
    FOR EACH ROW
    EXECUTE FUNCTION research.challenge_points_append_only_fn();

COMMIT;
