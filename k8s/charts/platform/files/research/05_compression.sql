SET search_path TO research;

DO $$
BEGIN
    BEGIN
        CREATE EXTENSION IF NOT EXISTS timescaledb;
        RAISE NOTICE 'TimescaleDB extension ENABLED — using chunk compression';
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'TimescaleDB extension NOT available — falling back to BRIN + TOAST';
    END;
END $$;

DROP INDEX IF EXISTS research.idx_alpha_ranking_version_datetime;
DROP INDEX IF EXISTS research.idx_alpha_tracking_version_datetime;

CREATE INDEX IF NOT EXISTS idx_alpha_tracking_brin_trade_date
    ON pool.alpha_tracking USING BRIN (trade_date) WITH (pages_per_range = 32);

CREATE INDEX IF NOT EXISTS idx_alpha_ranking_brin_session_d
    ON pool.alpha_ranking USING BRIN (session_d) WITH (pages_per_range = 32);

CREATE INDEX IF NOT EXISTS idx_alpha_health_brin_recorded
    ON research.alpha_health USING BRIN (recorded_at) WITH (pages_per_range = 32);

CREATE INDEX IF NOT EXISTS idx_alpha_health_run_recorded
    ON research.alpha_health (run_id, recorded_at DESC);

DO $$
DECLARE
    candidate TEXT;
    target_table REGCLASS;
    candidates TEXT[] := ARRAY[
        'research.alpha_health',
        'pool.alpha_tracking', 'pool.alpha_ranking',
        'research.run_result'
    ];
    part RECORD;
    applied_count INT := 0;
BEGIN
    FOREACH candidate IN ARRAY candidates LOOP
        BEGIN
            target_table := candidate::regclass;

            IF EXISTS (
                SELECT 1 FROM pg_partitioned_table WHERE partrelid = target_table
            ) THEN
                FOR part IN
                    SELECT inhrelid::regclass::text AS partition_name
                    FROM pg_inherits
                    WHERE inhparent = target_table
                LOOP
                    EXECUTE format(
                        'ALTER TABLE %s SET (toast_tuple_target = 128)',
                        part.partition_name
                    );
                    applied_count := applied_count + 1;
                END LOOP;
            ELSE
                EXECUTE format(
                    'ALTER TABLE %s SET (toast_tuple_target = 128)',
                    candidate
                );
                applied_count := applied_count + 1;
            END IF;
        EXCEPTION WHEN undefined_table THEN
            RAISE NOTICE 'TOAST: skipped % (not yet created)', candidate;
        END;
    END LOOP;

    RAISE NOTICE 'TOAST tuple target set on % tables/partitions', applied_count;
END $$;

CREATE OR REPLACE VIEW research.v_partition_sizes AS
SELECT
    schemaname || '.' || tablename AS partition_name,
    pg_total_relation_size(schemaname || '.' || tablename) AS total_bytes,
    pg_total_relation_size(schemaname || '.' || tablename) / 1024 / 1024 AS total_mb,
    pg_total_relation_size(schemaname || '.' || tablename) / 1024 / 1024 / 1024 AS total_gb,
    pg_size_pretty(pg_total_relation_size(schemaname || '.' || tablename)) AS pretty_size
FROM pg_tables
WHERE schemaname IN ('research', 'pool')
  AND (tablename LIKE '%_y%' OR tablename LIKE '%_default')
ORDER BY total_bytes DESC;

CREATE OR REPLACE FUNCTION research.partition_total_size(parent_table_name TEXT)
RETURNS BIGINT AS $$
DECLARE
    total BIGINT;
BEGIN
    SELECT COALESCE(SUM(pg_total_relation_size(
        schemaname || '.' || tablename
    )), 0)
    INTO total
    FROM pg_tables
    WHERE schemaname IN ('research', 'pool')
      AND tablename LIKE parent_table_name || '%';
    RETURN total;
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION research.partition_total_size(TEXT) IS
    'Tổng dung lượng (bytes) của tất cả partitions thuộc parent table. '
    'Dùng cho monitoring và trigger archival job.';

COMMENT ON VIEW research.v_partition_sizes IS
    'Liệt kê dung lượng từng partition trong research schema. '
    'Sort DESC để xem partition nào nặng nhất — partition đầu bảng '
    'là candidate đầu tiên cho archival sang Iceberg.';