BEGIN;

CREATE TABLE IF NOT EXISTS research.alpha (
    id                BIGSERIAL PRIMARY KEY,
    user_id           BIGINT NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
    name              TEXT NOT NULL,
    expression        TEXT NOT NULL,
    compiled_artifact JSONB NOT NULL DEFAULT '{}'::jsonb,
    settings          JSONB NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS research.alpha_tag (
    alpha_id BIGINT NOT NULL REFERENCES research.alpha(id) ON DELETE CASCADE,
    tag      TEXT NOT NULL CHECK (btrim(tag) <> ''),
    PRIMARY KEY (alpha_id, tag)
);

CREATE TABLE IF NOT EXISTS research.alpha_legacy_state (
    alpha_id          BIGINT PRIMARY KEY REFERENCES research.alpha(id) ON DELETE CASCADE,
    status            TEXT NOT NULL DEFAULT 'draft'
                      CHECK (status IN ('draft','simulated','submitted','os_testing','live','rejected','decommissioned')),
    submitted_at      TIMESTAMPTZ,
    submitted_run_id  BIGINT,
    submission_job_id UUID UNIQUE,
    pool_weight       NUMERIC(10,6),
    current_holdings  JSONB,
    retire_reason     JSONB,
    retired_at        TIMESTAMPTZ,
    last_error        TEXT,
    type_alpha        TEXT NOT NULL DEFAULT 'custom'
                      CHECK (type_alpha IN ('momentum','mean_reversion','ml','stat_arb','custom')),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT alpha_legacy_state_submit_triplet
        CHECK (
            (submitted_at IS NULL AND submitted_run_id IS NULL AND submission_job_id IS NULL)
            OR
            (submitted_at IS NOT NULL AND submitted_run_id IS NOT NULL AND submission_job_id IS NOT NULL)
        )
);

SELECT setval(
    pg_get_serial_sequence('research.alpha', 'id'),
    COALESCE((SELECT MAX(id) FROM research.alphas_version), 0) + 1000
);

CREATE TEMP TABLE tmp_run_alpha_map (
    run_id BIGINT PRIMARY KEY,
    target_alpha_id BIGINT NOT NULL
) ON COMMIT DROP;

CREATE OR REPLACE FUNCTION pg_temp.fill_settings(s JSONB, def JSONB)
RETURNS JSONB LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_object_agg(k, COALESCE(s->k, def->k))
    FROM jsonb_object_keys(def) k;
$$;

DO $$
DECLARE
    def_settings JSONB := '{
        "delay": 1,
        "decay": 0,
        "truncation": 0.08,
        "neutralization": "market",
        "pasteurize": "on",
        "nan_handling": "off",
        "book_size": 20000000.0,
        "test_period_years": 0,
        "universe": "TOP3000"
    }'::jsonb;
    v_rec RECORD;
    r_rec RECORD;
    primary_settings JSONB;
    new_alpha_id BIGINT;
    grp_rec RECORD;
    invalid_dup_count INT;
    has_invalid_dup BOOLEAN := FALSE;
    keep_id BIGINT;
    drop_id BIGINT;
    idx INT;
BEGIN
    FOR v_rec IN
        SELECT av.id AS vid, av.alpha_id AS parent_alpha_id, a.user_id, a.name,
               COALESCE(av.description, '') AS expression,
               COALESCE(av.parameters, '{}'::jsonb) AS compiled_artifact,
               av.status, av.submitted_at, av.submitted_run_id, av.submission_job_id,
               av.pool_weight, av.current_holdings, av.retire_reason, av.retired_at,
               av.last_error, av.type_alpha, av.created_at, av.updated_at,
               a.tags
        FROM research.alphas_version av
        JOIN research.alphas a ON a.id = av.alpha_id
        ORDER BY av.id
    LOOP
        primary_settings := NULL;
        IF v_rec.submitted_run_id IS NOT NULL THEN
            SELECT pg_temp.fill_settings(settings, def_settings)
            INTO primary_settings
            FROM research.alpha_runs
            WHERE id = v_rec.submitted_run_id;
        END IF;

        IF primary_settings IS NULL THEN
            SELECT pg_temp.fill_settings(settings, def_settings)
            INTO primary_settings
            FROM research.alpha_runs
            WHERE version_id = v_rec.vid
            ORDER BY id DESC
            LIMIT 1;
        END IF;

        IF primary_settings IS NULL THEN
            primary_settings := def_settings;
        END IF;

        INSERT INTO research.alpha (
            id, user_id, name, expression, compiled_artifact, settings, created_at, updated_at
        ) VALUES (
            v_rec.vid, v_rec.user_id, v_rec.name, v_rec.expression,
            v_rec.compiled_artifact, primary_settings, v_rec.created_at, v_rec.updated_at
        );

        INSERT INTO research.alpha_legacy_state (
            alpha_id, status, submitted_at, submitted_run_id, submission_job_id,
            pool_weight, current_holdings, retire_reason, retired_at,
            last_error, type_alpha, created_at, updated_at
        ) VALUES (
            v_rec.vid, v_rec.status, v_rec.submitted_at, v_rec.submitted_run_id,
            v_rec.submission_job_id, v_rec.pool_weight, v_rec.current_holdings,
            v_rec.retire_reason, v_rec.retired_at, v_rec.last_error,
            v_rec.type_alpha, v_rec.created_at, v_rec.updated_at
        );

        IF v_rec.tags IS NOT NULL THEN
            INSERT INTO research.alpha_tag (alpha_id, tag)
            SELECT v_rec.vid, btrim(t)
            FROM unnest(v_rec.tags) AS t
            WHERE btrim(t) <> ''
            ON CONFLICT DO NOTHING;
        END IF;

        FOR r_rec IN
            SELECT DISTINCT pg_temp.fill_settings(settings, def_settings) AS run_settings
            FROM research.alpha_runs
            WHERE version_id = v_rec.vid
        LOOP
            IF r_rec.run_settings = primary_settings THEN
                INSERT INTO tmp_run_alpha_map (run_id, target_alpha_id)
                SELECT id, v_rec.vid
                FROM research.alpha_runs
                WHERE version_id = v_rec.vid
                  AND pg_temp.fill_settings(settings, def_settings) = primary_settings;
            ELSE
                new_alpha_id := nextval(pg_get_serial_sequence('research.alpha', 'id'));

                INSERT INTO research.alpha (
                    id, user_id, name, expression, compiled_artifact, settings, created_at, updated_at
                ) VALUES (
                    new_alpha_id, v_rec.user_id, v_rec.name, v_rec.expression,
                    v_rec.compiled_artifact, r_rec.run_settings, v_rec.created_at, v_rec.updated_at
                );

                INSERT INTO research.alpha_legacy_state (
                    alpha_id, status, created_at, updated_at
                ) VALUES (
                    new_alpha_id, 'simulated', v_rec.created_at, v_rec.updated_at
                );

                IF v_rec.tags IS NOT NULL THEN
                    INSERT INTO research.alpha_tag (alpha_id, tag)
                    SELECT new_alpha_id, btrim(t)
                    FROM unnest(v_rec.tags) AS t
                    WHERE btrim(t) <> ''
                    ON CONFLICT DO NOTHING;
                END IF;

                INSERT INTO tmp_run_alpha_map (run_id, target_alpha_id)
                SELECT id, new_alpha_id
                FROM research.alpha_runs
                WHERE version_id = v_rec.vid
                  AND pg_temp.fill_settings(settings, def_settings) = r_rec.run_settings;
            END IF;
        END LOOP;
    END LOOP;

    FOR grp_rec IN
        SELECT user_id,
               md5(regexp_replace(btrim(expression), '\s+', ' ', 'g')) AS expr_hash,
               settings,
               array_agg(id ORDER BY id) AS alpha_ids
        FROM research.alpha
        GROUP BY user_id, md5(regexp_replace(btrim(expression), '\s+', ' ', 'g')), settings
        HAVING COUNT(*) > 1
    LOOP
        SELECT COUNT(*) INTO invalid_dup_count
        FROM research.alpha_legacy_state als
        WHERE als.alpha_id = ANY(grp_rec.alpha_ids)
          AND (
            als.status NOT IN ('draft', 'simulated')
            OR als.submitted_run_id IS NOT NULL
            OR EXISTS (SELECT 1 FROM research.pool_alpha_stop_params p WHERE p.version_id = als.alpha_id)
            OR EXISTS (SELECT 1 FROM research.pool_alpha_target p WHERE p.version_id = als.alpha_id)
            OR EXISTS (SELECT 1 FROM research.pool_alpha_cusum p WHERE p.version_id = als.alpha_id)
            OR EXISTS (SELECT 1 FROM research.alpha_tracking p WHERE p.version_id = als.alpha_id)
            OR EXISTS (SELECT 1 FROM research.alpha_ranking p WHERE p.version_id = als.alpha_id)
          );

        IF invalid_dup_count > 0 THEN
            RAISE NOTICE 'Va chạm unique index không được phép gộp: user_id=%, alpha_ids=%',
                grp_rec.user_id, grp_rec.alpha_ids;
            has_invalid_dup := TRUE;
        ELSE
            keep_id := grp_rec.alpha_ids[1];
            FOR idx IN 2 .. array_length(grp_rec.alpha_ids, 1) LOOP
                drop_id := grp_rec.alpha_ids[idx];
                RAISE NOTICE 'Gộp alpha trùng id=% về id=% (user_id=%)', drop_id, keep_id, grp_rec.user_id;

                UPDATE tmp_run_alpha_map
                SET target_alpha_id = keep_id
                WHERE target_alpha_id = drop_id;

                UPDATE research.backtest_info
                SET self_correlation_against_version_id = keep_id
                WHERE self_correlation_against_version_id = drop_id;

                INSERT INTO research.alpha_tag (alpha_id, tag)
                SELECT keep_id, tag
                FROM research.alpha_tag
                WHERE alpha_id = drop_id
                ON CONFLICT DO NOTHING;

                DELETE FROM research.alpha_tag WHERE alpha_id = drop_id;
                DELETE FROM research.alpha_legacy_state WHERE alpha_id = drop_id;
                DELETE FROM research.alpha WHERE id = drop_id;
            END LOOP;
        END IF;
    END LOOP;

    IF has_invalid_dup THEN
        RAISE EXCEPTION 'Migration dừng: phát hiện va chạm unique index không được phép gộp!';
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS alpha_user_formula_uq ON research.alpha
    (user_id, md5(regexp_replace(btrim(expression), '\s+', ' ', 'g')), settings);

ALTER TABLE research.alpha_runs DROP CONSTRAINT IF EXISTS alpha_runs_version_id_fkey;
ALTER TABLE research.alpha_runs RENAME COLUMN version_id TO alpha_id;

UPDATE research.alpha_runs r
SET alpha_id = m.target_alpha_id
FROM tmp_run_alpha_map m
WHERE r.id = m.run_id AND r.alpha_id <> m.target_alpha_id;

ALTER TABLE research.alpha_runs
    ADD CONSTRAINT alpha_runs_alpha_id_fkey
    FOREIGN KEY (alpha_id) REFERENCES research.alpha(id) ON DELETE RESTRICT;

ALTER TABLE research.alpha_runs
    ADD CONSTRAINT alpha_runs_id_alpha_id_key
    UNIQUE (id, alpha_id);

ALTER TABLE research.alpha_legacy_state
    ADD CONSTRAINT alpha_legacy_state_submitted_run_id_fkey
    FOREIGN KEY (submitted_run_id) REFERENCES research.alpha_runs(id) ON DELETE RESTRICT;

ALTER TABLE research.backtest_info DROP CONSTRAINT IF EXISTS backtest_info_version_id_fkey;
ALTER TABLE research.backtest_info DROP CONSTRAINT IF EXISTS backtest_info_self_correlation_against_version_id_fkey;
ALTER TABLE research.backtest_info RENAME COLUMN version_id TO alpha_id;
ALTER TABLE research.backtest_info RENAME COLUMN self_correlation_against_version_id TO self_correlation_against_alpha_id;

UPDATE research.backtest_info bi
SET alpha_id = r.alpha_id
FROM research.alpha_runs r
WHERE bi.run_id = r.id AND bi.alpha_id <> r.alpha_id;

ALTER TABLE research.backtest_info
    ADD CONSTRAINT backtest_info_alpha_id_fkey
    FOREIGN KEY (alpha_id) REFERENCES research.alpha(id) ON DELETE RESTRICT;

ALTER TABLE research.backtest_info
    ADD CONSTRAINT backtest_info_self_correlation_against_alpha_id_fkey
    FOREIGN KEY (self_correlation_against_alpha_id) REFERENCES research.alpha(id) ON DELETE SET NULL;

ALTER TABLE research.alpha_tracking DROP CONSTRAINT IF EXISTS alpha_tracking_version_id_fkey;
ALTER TABLE research.alpha_tracking RENAME COLUMN version_id TO alpha_id;
ALTER TABLE research.alpha_tracking
    ADD CONSTRAINT alpha_tracking_alpha_id_fkey
    FOREIGN KEY (alpha_id) REFERENCES research.alpha(id) ON DELETE CASCADE;

ALTER TABLE research.alpha_ranking DROP CONSTRAINT IF EXISTS alpha_ranking_version_id_fkey;
ALTER TABLE research.alpha_ranking RENAME COLUMN version_id TO alpha_id;
ALTER TABLE research.alpha_ranking
    ADD CONSTRAINT alpha_ranking_alpha_id_fkey
    FOREIGN KEY (alpha_id) REFERENCES research.alpha(id) ON DELETE CASCADE;

ALTER TABLE research.pool_alpha_stop_params DROP CONSTRAINT IF EXISTS pool_alpha_stop_params_version_id_fkey;
ALTER TABLE research.pool_alpha_stop_params RENAME COLUMN version_id TO alpha_id;
ALTER TABLE research.pool_alpha_stop_params
    ADD CONSTRAINT pool_alpha_stop_params_alpha_id_fkey
    FOREIGN KEY (alpha_id) REFERENCES research.alpha(id) ON DELETE CASCADE;

ALTER TABLE research.pool_alpha_cusum DROP CONSTRAINT IF EXISTS pool_alpha_cusum_version_id_fkey;
ALTER TABLE research.pool_alpha_cusum RENAME COLUMN version_id TO alpha_id;
ALTER TABLE research.pool_alpha_cusum
    ADD CONSTRAINT pool_alpha_cusum_alpha_id_fkey
    FOREIGN KEY (alpha_id) REFERENCES research.alpha(id) ON DELETE CASCADE;

ALTER TABLE research.pool_alpha_target DROP CONSTRAINT IF EXISTS pool_alpha_target_version_id_fkey;
ALTER TABLE research.pool_alpha_target RENAME COLUMN version_id TO alpha_id;
ALTER TABLE research.pool_alpha_target
    ADD CONSTRAINT pool_alpha_target_alpha_id_fkey
    FOREIGN KEY (alpha_id) REFERENCES research.alpha(id) ON DELETE CASCADE;

DROP TABLE IF EXISTS research.alphas_version CASCADE;
DROP TABLE IF EXISTS research.alphas CASCADE;

DROP INDEX IF EXISTS research.idx_alpha_runs_version_id;
CREATE INDEX IF NOT EXISTS idx_alpha_runs_alpha_id
    ON research.alpha_runs (alpha_id);

DROP INDEX IF EXISTS research.idx_alphas_version_alpha_id;
DROP INDEX IF EXISTS research.idx_alphas_version_live;
CREATE INDEX IF NOT EXISTS idx_alpha_legacy_state_live
    ON research.alpha_legacy_state (status)
    WHERE status = 'live';

DROP INDEX IF EXISTS research.idx_alpha_ranking_version_datetime;
CREATE INDEX IF NOT EXISTS idx_alpha_ranking_alpha_datetime
    ON research.alpha_ranking (alpha_id, datetime DESC);

DROP INDEX IF EXISTS research.idx_alpha_tracking_version_datetime;
CREATE INDEX IF NOT EXISTS idx_alpha_tracking_alpha_datetime
    ON research.alpha_tracking (alpha_id, datetime DESC);

SELECT setval(
    pg_get_serial_sequence('research.alpha', 'id'),
    COALESCE((SELECT MAX(id) FROM research.alpha), 1)
);

COMMIT;
