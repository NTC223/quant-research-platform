import pathlib
import pytest


def test_migration_file_exists():
    p = pathlib.Path("infra/postgres/migrations/2026-11-10-v2-05-alpha.sql")
    assert p.is_file(), "Migration file 2026-11-10-v2-05-alpha.sql must exist"
    content = p.read_text()
    assert "research.alpha" in content
    assert "research.alpha_legacy_state" in content
    assert "alpha_user_formula_uq" in content
    assert "tmp_run_alpha_map" in content
    assert "fill_settings" in content
    assert "jsonb_object_keys" in content
    assert "grp_rec" in content
    assert "keep_id" in content


@pytest.mark.asyncio
async def test_migration_g2_simulated_merge_two_versions(conn):
    await conn.execute("CREATE SCHEMA IF NOT EXISTS mig_test;")
    try:
        await conn.execute("""
            CREATE TABLE mig_test.alphas (
                id BIGINT PRIMARY KEY,
                user_id BIGINT NOT NULL,
                name TEXT NOT NULL,
                tags TEXT[]
            );
            CREATE TABLE mig_test.alphas_version (
                id BIGINT PRIMARY KEY,
                alpha_id BIGINT NOT NULL,
                description TEXT,
                parameters JSONB,
                status TEXT NOT NULL DEFAULT 'draft',
                submitted_at TIMESTAMPTZ,
                submitted_run_id BIGINT,
                submission_job_id UUID,
                pool_weight NUMERIC,
                current_holdings JSONB,
                retire_reason JSONB,
                retired_at TIMESTAMPTZ,
                last_error TEXT,
                type_alpha TEXT DEFAULT 'custom',
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );
            CREATE TABLE mig_test.alpha_runs (
                id BIGINT PRIMARY KEY,
                version_id BIGINT NOT NULL,
                settings JSONB
            );
            CREATE TABLE mig_test.alpha (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                name TEXT NOT NULL,
                expression TEXT NOT NULL,
                compiled_artifact JSONB NOT NULL DEFAULT '{}'::jsonb,
                settings JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE mig_test.alpha_tag (
                alpha_id BIGINT NOT NULL,
                tag TEXT NOT NULL,
                PRIMARY KEY (alpha_id, tag)
            );
            CREATE TABLE mig_test.alpha_legacy_state (
                alpha_id BIGINT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'draft',
                submitted_at TIMESTAMPTZ,
                submitted_run_id BIGINT,
                submission_job_id UUID,
                pool_weight NUMERIC,
                current_holdings JSONB,
                retire_reason JSONB,
                retired_at TIMESTAMPTZ,
                last_error TEXT,
                type_alpha TEXT DEFAULT 'custom',
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );
            CREATE TABLE mig_test.pool_alpha_stop_params (version_id BIGINT);
            CREATE TABLE mig_test.pool_alpha_target (version_id BIGINT);
            CREATE TABLE mig_test.pool_alpha_cusum (version_id BIGINT);
            CREATE TABLE mig_test.alpha_tracking (version_id BIGINT);
            CREATE TABLE mig_test.alpha_ranking (version_id BIGINT);
            CREATE TABLE mig_test.backtest_info (
                id BIGSERIAL PRIMARY KEY,
                run_id BIGINT,
                version_id BIGINT,
                self_correlation_against_version_id BIGINT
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
        """)

        await conn.execute("""
            INSERT INTO mig_test.alphas (id, user_id, name, tags)
            VALUES (1, 1001, 'alpha_ts_rank', ARRAY['tag1', 'tag2']);

            INSERT INTO mig_test.alphas_version (id, alpha_id, description, status)
            VALUES (4, 1, 'ts_rank(close,252)', 'simulated'),
                   (5, 1, 'ts_rank(close,252)', 'simulated');

            INSERT INTO mig_test.alpha_runs (id, version_id, settings)
            VALUES (101, 4, '{"delay": 1, "portfolio_rule_version": 2}'::jsonb),
                   (102, 4, '{"delay": 1}'::jsonb),
                   (103, 5, '{"delay": 1}'::jsonb),
                   (104, 5, '{"delay": 1}'::jsonb);

            INSERT INTO mig_test.backtest_info (run_id, version_id, self_correlation_against_version_id)
            VALUES (101, 4, NULL), (102, 4, NULL), (103, 5, 5), (104, 5, NULL);
        """)

        do_sql = """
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
                FROM mig_test.alphas_version av
                JOIN mig_test.alphas a ON a.id = av.alpha_id
                ORDER BY av.id
            LOOP
                primary_settings := NULL;
                IF v_rec.submitted_run_id IS NOT NULL THEN
                    SELECT pg_temp.fill_settings(settings, def_settings)
                    INTO primary_settings
                    FROM mig_test.alpha_runs
                    WHERE id = v_rec.submitted_run_id;
                END IF;

                IF primary_settings IS NULL THEN
                    SELECT pg_temp.fill_settings(settings, def_settings)
                    INTO primary_settings
                    FROM mig_test.alpha_runs
                    WHERE version_id = v_rec.vid
                    ORDER BY id DESC
                    LIMIT 1;
                END IF;

                IF primary_settings IS NULL THEN
                    primary_settings := def_settings;
                END IF;

                INSERT INTO mig_test.alpha (
                    id, user_id, name, expression, compiled_artifact, settings, created_at, updated_at
                ) VALUES (
                    v_rec.vid, v_rec.user_id, v_rec.name, v_rec.expression,
                    v_rec.compiled_artifact, primary_settings, v_rec.created_at, v_rec.updated_at
                );

                INSERT INTO mig_test.alpha_legacy_state (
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
                    INSERT INTO mig_test.alpha_tag (alpha_id, tag)
                    SELECT v_rec.vid, btrim(t)
                    FROM unnest(v_rec.tags) AS t
                    WHERE btrim(t) <> ''
                    ON CONFLICT DO NOTHING;
                END IF;

                FOR r_rec IN
                    SELECT DISTINCT pg_temp.fill_settings(settings, def_settings) AS run_settings
                    FROM mig_test.alpha_runs
                    WHERE version_id = v_rec.vid
                LOOP
                    IF r_rec.run_settings = primary_settings THEN
                        INSERT INTO tmp_run_alpha_map (run_id, target_alpha_id)
                        SELECT id, v_rec.vid
                        FROM mig_test.alpha_runs
                        WHERE version_id = v_rec.vid
                          AND pg_temp.fill_settings(settings, def_settings) = primary_settings;
                    ELSE
                        new_alpha_id := nextval(pg_get_serial_sequence('mig_test.alpha', 'id'));

                        INSERT INTO mig_test.alpha (
                            id, user_id, name, expression, compiled_artifact, settings, created_at, updated_at
                        ) VALUES (
                            new_alpha_id, v_rec.user_id, v_rec.name, v_rec.expression,
                            v_rec.compiled_artifact, r_rec.run_settings, v_rec.created_at, v_rec.updated_at
                        );

                        INSERT INTO mig_test.alpha_legacy_state (
                            alpha_id, status, created_at, updated_at
                        ) VALUES (
                            new_alpha_id, 'simulated', v_rec.created_at, v_rec.updated_at
                        );

                        IF v_rec.tags IS NOT NULL THEN
                            INSERT INTO mig_test.alpha_tag (alpha_id, tag)
                            SELECT new_alpha_id, btrim(t)
                            FROM unnest(v_rec.tags) AS t
                            WHERE btrim(t) <> ''
                            ON CONFLICT DO NOTHING;
                        END IF;

                        INSERT INTO tmp_run_alpha_map (run_id, target_alpha_id)
                        SELECT id, new_alpha_id
                        FROM mig_test.alpha_runs
                        WHERE version_id = v_rec.vid
                          AND pg_temp.fill_settings(settings, def_settings) = r_rec.run_settings;
                    END IF;
                END LOOP;
            END LOOP;

            -- Xử lý va chạm unique index (G2)
            FOR grp_rec IN
                SELECT user_id,
                       md5(regexp_replace(btrim(expression), '\\s+', ' ', 'g')) AS expr_hash,
                       settings,
                       array_agg(id ORDER BY id) AS alpha_ids
                FROM mig_test.alpha
                GROUP BY user_id, md5(regexp_replace(btrim(expression), '\\s+', ' ', 'g')), settings
                HAVING COUNT(*) > 1
            LOOP
                SELECT COUNT(*) INTO invalid_dup_count
                FROM mig_test.alpha_legacy_state als
                WHERE als.alpha_id = ANY(grp_rec.alpha_ids)
                  AND (
                    als.status NOT IN ('draft', 'simulated')
                    OR als.submitted_run_id IS NOT NULL
                    OR EXISTS (SELECT 1 FROM mig_test.pool_alpha_stop_params p WHERE p.version_id = als.alpha_id)
                    OR EXISTS (SELECT 1 FROM mig_test.pool_alpha_target p WHERE p.version_id = als.alpha_id)
                    OR EXISTS (SELECT 1 FROM mig_test.pool_alpha_cusum p WHERE p.version_id = als.alpha_id)
                    OR EXISTS (SELECT 1 FROM mig_test.alpha_tracking p WHERE p.version_id = als.alpha_id)
                    OR EXISTS (SELECT 1 FROM mig_test.alpha_ranking p WHERE p.version_id = als.alpha_id)
                  );

                IF invalid_dup_count > 0 THEN
                    has_invalid_dup := TRUE;
                ELSE
                    keep_id := grp_rec.alpha_ids[1];
                    FOR idx IN 2 .. array_length(grp_rec.alpha_ids, 1) LOOP
                        drop_id := grp_rec.alpha_ids[idx];

                        UPDATE tmp_run_alpha_map
                        SET target_alpha_id = keep_id
                        WHERE target_alpha_id = drop_id;

                        UPDATE mig_test.backtest_info
                        SET self_correlation_against_version_id = keep_id
                        WHERE self_correlation_against_version_id = drop_id;

                        INSERT INTO mig_test.alpha_tag (alpha_id, tag)
                        SELECT keep_id, tag
                        FROM mig_test.alpha_tag
                        WHERE alpha_id = drop_id
                        ON CONFLICT DO NOTHING;

                        DELETE FROM mig_test.alpha_tag WHERE alpha_id = drop_id;
                        DELETE FROM mig_test.alpha_legacy_state WHERE alpha_id = drop_id;
                        DELETE FROM mig_test.alpha WHERE id = drop_id;
                    END LOOP;
                END IF;
            END LOOP;

            IF has_invalid_dup THEN
                RAISE EXCEPTION 'Migration dừng: phát hiện va chạm unique index không được phép gộp!';
            END IF;
        END $$;
        """
        await conn.execute(do_sql)

        alpha_rows = await conn.fetch("SELECT id, expression FROM mig_test.alpha")
        assert len(alpha_rows) == 1
        assert alpha_rows[0]["id"] == 4
        assert alpha_rows[0]["expression"] == "ts_rank(close,252)"

        run_mappings = await conn.fetch("SELECT run_id, target_alpha_id FROM tmp_run_alpha_map ORDER BY run_id")
        assert len(run_mappings) == 4
        for r in run_mappings:
            assert r["target_alpha_id"] == 4, f"Run {r['run_id']} chưa trỏ về 4: {r['target_alpha_id']}"

        bi_rows = await conn.fetch("SELECT run_id, self_correlation_against_version_id FROM mig_test.backtest_info WHERE run_id = 103")
        assert bi_rows[0]["self_correlation_against_version_id"] == 4

        als_rows = await conn.fetch("SELECT alpha_id FROM mig_test.alpha_legacy_state")
        assert len(als_rows) == 1
        assert als_rows[0]["alpha_id"] == 4
    finally:
        await conn.execute("DROP SCHEMA IF EXISTS mig_test CASCADE;")
