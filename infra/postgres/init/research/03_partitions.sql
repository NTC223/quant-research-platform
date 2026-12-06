SET search_path TO research;

CREATE OR REPLACE FUNCTION create_partition_if_not_exists(
    parent_table   TEXT,
    partition_name TEXT,
    range_from     TEXT,
    range_to       TEXT
) RETURNS VOID AS $$
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS %I PARTITION OF %I FOR VALUES FROM (%L) TO (%L)',
        partition_name, parent_table, range_from, range_to
    );
EXCEPTION
    WHEN duplicate_table THEN
        RAISE NOTICE 'Partition %.% already exists, skipping', parent_table, partition_name;
END;
$$ LANGUAGE plpgsql;

SET search_path TO pool, research;
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m01', '2026-01-01', '2026-02-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m02', '2026-02-01', '2026-03-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m03', '2026-03-01', '2026-04-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m04', '2026-04-01', '2026-05-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m05', '2026-05-01', '2026-06-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m06', '2026-06-01', '2026-07-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m07', '2026-07-01', '2026-08-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m08', '2026-08-01', '2026-09-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m09', '2026-09-01', '2026-10-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m10', '2026-10-01', '2026-11-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m11', '2026-11-01', '2026-12-01');
SELECT create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y2026m12', '2026-12-01', '2027-01-01');
CREATE TABLE IF NOT EXISTS pool.alpha_ranking_default PARTITION OF pool.alpha_ranking DEFAULT;

SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m01', '2026-01-01', '2026-02-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m02', '2026-02-01', '2026-03-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m03', '2026-03-01', '2026-04-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m04', '2026-04-01', '2026-05-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m05', '2026-05-01', '2026-06-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m06', '2026-06-01', '2026-07-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m07', '2026-07-01', '2026-08-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m08', '2026-08-01', '2026-09-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m09', '2026-09-01', '2026-10-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m10', '2026-10-01', '2026-11-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m11', '2026-11-01', '2026-12-01');
SELECT create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y2026m12', '2026-12-01', '2027-01-01');
CREATE TABLE IF NOT EXISTS pool.alpha_tracking_default PARTITION OF pool.alpha_tracking DEFAULT;
SET search_path TO research;