BEGIN;

SET search_path = pool, research, auth, community, public;

CREATE TABLE IF NOT EXISTS pool.night (
    session_d        DATE PRIMARY KEY,
    trade_date       DATE NOT NULL UNIQUE,
    state            TEXT NOT NULL CHECK (state IN ('open', 'finalizing', 'closed')),
    held             BOOLEAN NOT NULL DEFAULT false,
    held_reason      TEXT,
    filled_fields    JSONB NOT NULL DEFAULT '{}'::jsonb,
    timings          JSONB NOT NULL DEFAULT '{}'::jsonb,
    finalized_late   BOOLEAN NOT NULL DEFAULT false,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS pool.night_run (
    session_d        DATE NOT NULL REFERENCES pool.night(session_d),
    run_no           INT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('partial', 'finalize')),
    build_id         TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_d, run_no)
);

CREATE TABLE IF NOT EXISTS pool.night_alpha (
    session_d          DATE NOT NULL REFERENCES pool.night(session_d),
    alpha_id           BIGINT NOT NULL REFERENCES pool.member(alpha_id),
    skipped_est_ram_gb DOUBLE PRECISION,
    PRIMARY KEY (session_d, alpha_id)
);

CREATE TABLE IF NOT EXISTS pool.night_batch (
    session_d        DATE NOT NULL,
    run_no           INT NOT NULL,
    batch_no         INT NOT NULL,
    est_ram_gb       DOUBLE PRECISION NOT NULL,
    tail_rows        JSONB NOT NULL DEFAULT '{}'::jsonb,
    state            TEXT NOT NULL CHECK (state IN ('planned', 'done', 'failed', 'abandoned')),
    drafts_written   INT,
    finished_at      TIMESTAMPTZ,
    error            TEXT,
    PRIMARY KEY (session_d, run_no, batch_no),
    FOREIGN KEY (session_d, run_no) REFERENCES pool.night_run (session_d, run_no)
);

CREATE TABLE IF NOT EXISTS pool.night_batch_alpha (
    session_d        DATE NOT NULL,
    run_no           INT NOT NULL,
    batch_no         INT NOT NULL,
    alpha_id         BIGINT NOT NULL,
    PRIMARY KEY (session_d, run_no, batch_no, alpha_id),
    UNIQUE (session_d, run_no, alpha_id),
    FOREIGN KEY (session_d, run_no, batch_no) REFERENCES pool.night_batch (session_d, run_no, batch_no),
    FOREIGN KEY (session_d, alpha_id) REFERENCES pool.night_alpha (session_d, alpha_id)
);

CREATE TABLE IF NOT EXISTS pool.night_batch_node (
    session_d        DATE NOT NULL,
    run_no           INT NOT NULL,
    batch_no         INT NOT NULL,
    node_id          TEXT NOT NULL,
    PRIMARY KEY (session_d, run_no, batch_no, node_id),
    FOREIGN KEY (session_d, run_no, batch_no) REFERENCES pool.night_batch (session_d, run_no, batch_no)
);

CREATE TABLE IF NOT EXISTS pool.night_node (
    session_d        DATE NOT NULL,
    node_id          TEXT NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ('waiting', 'computed', 'failed', 'not_run')),
    waiting_on       JSONB NOT NULL DEFAULT '{}'::jsonb,
    error            TEXT,
    run_no           INT NOT NULL,
    batch_no         INT,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_d, node_id),
    FOREIGN KEY (session_d, run_no) REFERENCES pool.night_run (session_d, run_no),
    FOREIGN KEY (session_d, run_no, batch_no) REFERENCES pool.night_batch (session_d, run_no, batch_no)
);

CREATE TABLE IF NOT EXISTS pool.alpha_target (
    alpha_id          BIGINT NOT NULL REFERENCES pool.member(alpha_id),
    trade_date        DATE NOT NULL REFERENCES pool.night(trade_date),
    holdings          JSONB NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    weight            NUMERIC(10,6),
    PRIMARY KEY (alpha_id, trade_date)
);

CREATE TABLE IF NOT EXISTS pool.alpha_tracking (
    alpha_id       BIGINT NOT NULL,
    trade_date     DATE NOT NULL,
    daily_pnl      NUMERIC(20,8),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (alpha_id, trade_date),
    FOREIGN KEY (alpha_id, trade_date) REFERENCES pool.alpha_target (alpha_id, trade_date)
) PARTITION BY RANGE (trade_date);

CREATE TABLE IF NOT EXISTS pool.alpha_cusum (
    alpha_id          BIGINT NOT NULL,
    trade_date        DATE NOT NULL,
    s                 DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (alpha_id, trade_date),
    FOREIGN KEY (alpha_id, trade_date) REFERENCES pool.alpha_tracking (alpha_id, trade_date)
);

CREATE TABLE IF NOT EXISTS pool.alpha_ranking (
    alpha_id         BIGINT      NOT NULL REFERENCES pool.member(alpha_id),
    session_d        DATE        NOT NULL REFERENCES pool.night(session_d),
    rank_score       NUMERIC(10,6),
    rank_status      TEXT        NOT NULL
                         CHECK (rank_status IN ('ranked','new','undefined','stale')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    backfilled_days  INT,
    PRIMARY KEY (alpha_id, session_d)
) PARTITION BY RANGE (session_d);

CREATE TABLE IF NOT EXISTS pool.mega_alpha_run (
    trade_date        DATE PRIMARY KEY REFERENCES pool.night(trade_date),
    method            TEXT NOT NULL,
    filled_zero_days  INT NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS pool.mega_alpha_target (
    trade_date        DATE NOT NULL REFERENCES pool.mega_alpha_run(trade_date),
    security_id       TEXT NOT NULL,
    target_dollar     NUMERIC(20,4) NOT NULL,
    PRIMARY KEY (trade_date, security_id)
);

CREATE TABLE IF NOT EXISTS pool.mega_alpha_tracking (
    trade_date        DATE PRIMARY KEY REFERENCES pool.night(trade_date),
    daily_pnl         NUMERIC(20,8)
);

DO $$
DECLARE m date;
BEGIN
    FOR m IN SELECT generate_series(date '2026-01-01', date '2026-12-01', interval '1 month')::date LOOP
        PERFORM research.create_partition_if_not_exists('alpha_tracking', 'alpha_tracking_y' || to_char(m, 'YYYY"m"MM'),
                                                        m::text, (m + interval '1 month')::date::text);
        PERFORM research.create_partition_if_not_exists('alpha_ranking', 'alpha_ranking_y' || to_char(m, 'YYYY"m"MM'),
                                                        m::text, (m + interval '1 month')::date::text);
    END LOOP;
END $$;
CREATE TABLE IF NOT EXISTS pool.alpha_tracking_default PARTITION OF pool.alpha_tracking DEFAULT;
CREATE TABLE IF NOT EXISTS pool.alpha_ranking_default PARTITION OF pool.alpha_ranking DEFAULT;

INSERT INTO pool.night (session_d, trade_date, state, held, held_reason, filled_fields, timings, finalized_late, updated_at)
SELECT session_d, target, state, held, held_reason, filled_fields, timings - 'finalize_run_no', finalized_late,
       coalesce(updated_at, now())
  FROM research.pool_night;

WITH runs AS (
    SELECT session_d, run_no, max(build_id) AS build_id FROM research.pool_night_batch GROUP BY 1, 2
    UNION
    SELECT session_d, run_no, NULL FROM research.pool_night_node nn
     WHERE NOT EXISTS (SELECT 1 FROM research.pool_night_batch b WHERE b.session_d = nn.session_d AND b.run_no = nn.run_no)
     GROUP BY 1, 2
)
INSERT INTO pool.night_run (session_d, run_no, kind, build_id, created_at)
SELECT r.session_d, r.run_no,
       CASE WHEN n.timings ? 'finalize_run_no' THEN
                CASE WHEN r.run_no = (n.timings->>'finalize_run_no')::int THEN 'finalize' ELSE 'partial' END
            WHEN n.state = 'closed' AND r.run_no = max(r.run_no) OVER (PARTITION BY r.session_d) THEN 'finalize'
            ELSE 'partial' END,
       CASE WHEN (n.timings ? 'finalize_run_no' AND r.run_no = (n.timings->>'finalize_run_no')::int)
              OR (NOT n.timings ? 'finalize_run_no' AND n.state = 'closed'
                  AND r.run_no = max(r.run_no) OVER (PARTITION BY r.session_d))
            THEN coalesce(nullif(r.build_id, ''), n.data_build_id)
            ELSE nullif(r.build_id, '') END,
       coalesce(n.updated_at, now())
  FROM runs r JOIN research.pool_night n USING (session_d);

INSERT INTO pool.night_run (session_d, run_no, kind, build_id, created_at)
SELECT n.session_d, x.run_no, 'partial', NULL, coalesce(n.updated_at, now())
  FROM research.pool_night n
  CROSS JOIN LATERAL (
      SELECT g AS run_no FROM generate_series(1, n.partial_runs + 100) g
       WHERE NOT EXISTS (SELECT 1 FROM pool.night_run r WHERE r.session_d = n.session_d AND r.run_no = g)
       ORDER BY g
       LIMIT greatest(n.partial_runs
                      - (SELECT count(*) FROM pool.night_run r WHERE r.session_d = n.session_d AND r.kind = 'partial'), 0)
  ) x;

INSERT INTO pool.night_run (session_d, run_no, kind, build_id, created_at)
SELECT n.session_d,
       coalesce((SELECT max(run_no) FROM pool.night_run r WHERE r.session_d = n.session_d), 0) + 1,
       'finalize', n.data_build_id, coalesce(n.updated_at, now())
  FROM research.pool_night n
 WHERE n.state = 'closed'
   AND NOT EXISTS (SELECT 1 FROM pool.night_run r WHERE r.session_d = n.session_d AND r.kind = 'finalize');

INSERT INTO pool.night_alpha (session_d, alpha_id, skipped_est_ram_gb)
SELECT n.session_d, x.alpha_id, (n.skipped_alphas->>x.alpha_id::text)::float8
  FROM research.pool_night n
  CROSS JOIN LATERAL (SELECT DISTINCT unnest(n.alpha_ids) AS alpha_id) x;

INSERT INTO pool.night_batch (session_d, run_no, batch_no, est_ram_gb, tail_rows, state, drafts_written, finished_at, error)
SELECT session_d, run_no, batch_no, est_ram_gb, tail_rows, state, drafts_written, finished_at, error
  FROM research.pool_night_batch;

INSERT INTO pool.night_batch_alpha (session_d, run_no, batch_no, alpha_id)
SELECT DISTINCT b.session_d, b.run_no, b.batch_no, x
  FROM research.pool_night_batch b, unnest(b.alpha_ids) x;

INSERT INTO pool.night_batch_node (session_d, run_no, batch_no, node_id)
SELECT DISTINCT b.session_d, b.run_no, b.batch_no, x
  FROM research.pool_night_batch b, unnest(b.node_ids) x;

INSERT INTO pool.night_node (session_d, node_id, state, waiting_on, error, run_no, batch_no, updated_at)
SELECT session_d, node_id, state, waiting_on, error, run_no, batch_no, updated_at
  FROM research.pool_night_node;

INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at, weight)
SELECT t.alpha_id, t.session_date, t.holdings, t.created_at, tr.weight
  FROM research.pool_alpha_target t
  LEFT JOIN research.pool_night n ON n.target = t.session_date
  LEFT JOIN research.alpha_tracking tr
         ON tr.alpha_id = t.alpha_id AND (tr.datetime AT TIME ZONE 'UTC')::date = n.session_d;

DO $$
DECLARE lost int;
BEGIN
    SELECT count(*) INTO lost
      FROM research.alpha_tracking tr
     WHERE tr.weight IS NOT NULL
       AND NOT EXISTS (
           SELECT 1 FROM research.pool_night n JOIN pool.alpha_target t ON t.trade_date = n.target
            WHERE n.session_d = (tr.datetime AT TIME ZONE 'UTC')::date AND t.alpha_id = tr.alpha_id);
    IF lost > 0 THEN
        RAISE EXCEPTION 'Còn % dòng alpha_tracking.weight không có alpha_target của phiên kế tiếp', lost;
    END IF;
END $$;

INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl, created_at)
SELECT alpha_id, (datetime AT TIME ZONE 'UTC')::date, daily_pnl, created_at
  FROM research.alpha_tracking
 WHERE daily_pnl IS NOT NULL;

INSERT INTO pool.alpha_cusum (alpha_id, trade_date, s)
SELECT alpha_id, run_date, s FROM research.pool_alpha_cusum;

DO $$
DECLARE orphan int;
BEGIN
    SELECT count(*) INTO orphan FROM research.alpha_ranking r
     WHERE NOT EXISTS (SELECT 1 FROM research.pool_night n WHERE n.session_d = (r.datetime AT TIME ZONE 'UTC')::date);
    IF orphan > 0 THEN
        RAISE EXCEPTION 'Có % dòng alpha_ranking có session_d không thuộc pool.night', orphan;
    END IF;
END $$;

INSERT INTO pool.alpha_ranking (alpha_id, session_d, rank_score, rank_status, created_at, backfilled_days)
SELECT alpha_id, (datetime AT TIME ZONE 'UTC')::date, rank_score, rank_status, created_at,
       (metrics_snapshot->>'backfilled_days')::int
  FROM research.alpha_ranking;

INSERT INTO pool.mega_alpha_run (trade_date, method, filled_zero_days, created_at)
SELECT n.target, r.method, r.filled_zero_days, r.created_at
  FROM research.mega_alpha_run r JOIN research.pool_night n ON n.session_d = r.run_date
 WHERE r.method <> 'held' AND NOT r.held;

INSERT INTO pool.mega_alpha_target (trade_date, security_id, target_dollar)
SELECT n.target, t.security_id, t.target_dollar
  FROM research.mega_alpha_target t
  JOIN research.mega_alpha_run r ON r.run_date = t.run_date
  JOIN research.pool_night n ON n.session_d = t.run_date
 WHERE r.method <> 'held' AND NOT r.held;

INSERT INTO pool.mega_alpha_tracking (trade_date, daily_pnl)
SELECT run_date, daily_pnl FROM research.mega_alpha_tracking;

DO $$
DECLARE miss int;
BEGIN
    SELECT count(*) INTO miss FROM research.mega_alpha_run r
     WHERE r.method <> 'held' AND NOT r.held
       AND NOT EXISTS (SELECT 1 FROM research.pool_night n WHERE n.session_d = r.run_date);
    IF miss > 0 THEN
        RAISE EXCEPTION 'Có % dòng mega_alpha_run không có pool_night cùng session_d', miss;
    END IF;
END $$;

DROP TABLE research.mega_alpha_target, research.mega_alpha_run, research.mega_alpha_tracking,
           research.pool_alpha_cusum, research.alpha_tracking, research.alpha_ranking,
           research.pool_alpha_target, research.pool_night_node, research.pool_night_batch, research.pool_night;

CREATE INDEX IF NOT EXISTS idx_alpha_ranking_session_score
    ON pool.alpha_ranking (session_d, rank_score DESC);

CREATE INDEX IF NOT EXISTS idx_pool_alpha_target_trade_date
    ON pool.alpha_target (trade_date);

CREATE INDEX IF NOT EXISTS idx_pool_night_node_state
    ON pool.night_node (session_d, state);

CREATE INDEX IF NOT EXISTS idx_alpha_tracking_brin_trade_date
    ON pool.alpha_tracking USING BRIN (trade_date) WITH (pages_per_range = 32);

CREATE INDEX IF NOT EXISTS idx_alpha_ranking_brin_session_d
    ON pool.alpha_ranking USING BRIN (session_d) WITH (pages_per_range = 32);

COMMIT;
