SET search_path TO research, pool, auth, community, public;

CREATE TABLE IF NOT EXISTS auth.users (
    id               BIGSERIAL PRIMARY KEY,
    username         TEXT NOT NULL UNIQUE,
    email            TEXT NOT NULL UNIQUE,
    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
    email_verified   BOOLEAN NOT NULL DEFAULT FALSE,
    keycloak_id      TEXT UNIQUE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS auth.user_profiles (
    user_id         BIGINT PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    first_name      TEXT CHECK (char_length(first_name) <= 100),
    last_name       TEXT CHECK (char_length(last_name) <= 100),
    legal_name      TEXT CHECK (char_length(legal_name) <= 200),
    phone           TEXT CHECK (char_length(phone) <= 20),
    sms_consent     BOOLEAN NOT NULL DEFAULT FALSE,
    gender          TEXT CHECK (gender IN ('male', 'female', 'other', 'prefer_not')),
    photo_url       TEXT CHECK (char_length(photo_url) <= 300),
    show_photo      BOOLEAN NOT NULL DEFAULT FALSE,
    show_name       BOOLEAN NOT NULL DEFAULT FALSE,
    country         TEXT CHECK (char_length(country) <= 100),
    city            TEXT CHECK (char_length(city) <= 100),
    university      TEXT CHECK (char_length(university) <= 200),
    degree          TEXT CHECK (char_length(degree) <= 100),
    graduation_year INT  CHECK (graduation_year BETWEEN 1950 AND 2100),
    major           TEXT CHECK (char_length(major) <= 200),
    gpa             NUMERIC(4,2) CHECK (gpa >= 0),
    max_gpa         NUMERIC(4,2) CHECK (max_gpa > 0),
    is_stem         BOOLEAN,
    is_employed     BOOLEAN,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (gpa IS NULL OR max_gpa IS NULL OR gpa <= max_gpa)
);

CREATE TABLE IF NOT EXISTS auth.web_staff (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CONSTRAINT web_staff_role_check CHECK (role IN ('moderator', 'lead')),
    granted_by  BIGINT REFERENCES auth.users(id) ON DELETE SET NULL,
    granted_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    revoked_at  TIMESTAMPTZ,
    revoked_by  BIGINT REFERENCES auth.users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS auth.web_staff_audit (
    id            BIGSERIAL PRIMARY KEY,
    actor_user_id BIGINT REFERENCES auth.users(id) ON DELETE SET NULL,
    actor_kind    TEXT NOT NULL CONSTRAINT web_staff_audit_actor_kind_check CHECK (actor_kind IN ('staff', 'cli')),
    action        TEXT NOT NULL,
    target_type   TEXT NOT NULL,
    target_id     BIGINT,
    before        JSONB,
    after         JSONB,
    reason        TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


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

CREATE UNIQUE INDEX IF NOT EXISTS alpha_user_formula_uq ON research.alpha
    (user_id, md5(regexp_replace(btrim(expression), '\s+', ' ', 'g')), settings);

CREATE TABLE IF NOT EXISTS research.alpha_tag (
    alpha_id BIGINT NOT NULL REFERENCES research.alpha(id) ON DELETE CASCADE,
    tag      TEXT NOT NULL CHECK (btrim(tag) <> ''),
    PRIMARY KEY (alpha_id, tag)
);

CREATE TABLE IF NOT EXISTS alpha_runs (
    id           BIGSERIAL PRIMARY KEY,
    alpha_id     BIGINT NOT NULL REFERENCES research.alpha(id) ON DELETE RESTRICT,
    job_id       UUID UNIQUE,
    trigger_type TEXT   NOT NULL
                     CHECK (trigger_type IN ('manual','os_validation','rule_resim','schedule')),
    status       TEXT   NOT NULL DEFAULT 'queued'
                     CHECK (status IN ('queued','running','success','failed','cancelled')),
    started_at   TIMESTAMPTZ,
    ended_at     TIMESTAMPTZ,
    error_msg    TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source_snapshot_ids  JSONB,
    data_build_id        TEXT,
    dsl_version          TEXT,
    operator_registry_version TEXT,
    catalog_version      TEXT,
    anchor_date          DATE,
    portfolio_rule_version TEXT,
    UNIQUE (id, alpha_id),
    CONSTRAINT alpha_runs_end_after_start
        CHECK (ended_at IS NULL OR ended_at >= started_at)
);

CREATE TABLE IF NOT EXISTS research.alpha_submission (
    id           BIGSERIAL PRIMARY KEY,
    alpha_id     BIGINT NOT NULL REFERENCES research.alpha(id),
    submitted_at TIMESTAMPTZ NOT NULL,
    job_id       UUID NOT NULL UNIQUE,
    is_run_id    BIGINT NOT NULL,
    os_run_id    BIGINT UNIQUE,
    stage        TEXT NOT NULL,
    verdict      TEXT,
    reason       JSONB,
    decided_at   TIMESTAMPTZ,
    last_error   TEXT,
    updated_at   TIMESTAMPTZ NOT NULL,
    os_deferred_since TIMESTAMPTZ,
    FOREIGN KEY (is_run_id, alpha_id) REFERENCES alpha_runs(id, alpha_id),
    FOREIGN KEY (os_run_id, alpha_id) REFERENCES alpha_runs(id, alpha_id),
    CONSTRAINT alpha_submission_os_deferred_check
        CHECK (os_deferred_since IS NULL OR (stage = 'os' AND verdict IS NULL))
);


CREATE TABLE IF NOT EXISTS run_result (
    run_id               BIGINT PRIMARY KEY REFERENCES alpha_runs(id) ON DELETE CASCADE,
    sharpe               NUMERIC,
    margin               NUMERIC,
    mdd                  NUMERIC,
    hitrate              NUMERIC,
    returns              NUMERIC,
    volatility           NUMERIC,
    turnover             NUMERIC,
    daily_returns        JSONB,
    positions            JSONB,
    fitness              NUMERIC,
    subuniverse_sharpe   NUMERIC,
    train_test_metrics   JSONB,
    yearly_metrics       JSONB,
    weight_distribution  JSONB,
    is_gate              JSONB,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS self_correlation_check (
    id                   BIGSERIAL PRIMARY KEY,
    run_id               BIGINT NOT NULL REFERENCES alpha_runs(id) ON DELETE CASCADE,
    request_id           UUID NOT NULL UNIQUE,
    checked_at           TIMESTAMPTZ NOT NULL,
    max_corr             FLOAT8,
    min_corr             FLOAT8,
    against_alpha_id     BIGINT REFERENCES research.alpha(id) ON DELETE SET NULL,
    correlated_alphas    JSONB,
    passed               BOOLEAN,
    error                TEXT
);

CREATE TABLE IF NOT EXISTS alpha_health (
    id            BIGSERIAL PRIMARY KEY,
    run_id        BIGINT NOT NULL REFERENCES alpha_runs(id) ON DELETE CASCADE,
    cpu_usage_pct NUMERIC(7,2),
    ram_usage_mb  NUMERIC(10,2),
    cpu_seconds   NUMERIC(12,2),
    wall_seconds  NUMERIC(12,2),
    worker_id     TEXT,
    outcome       TEXT,
    recorded_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT alpha_health_outcome_check
        CHECK (outcome IN ('success', 'failed', 'oom', 'timeout', 'cancelled')),
    CONSTRAINT alpha_health_run_id_key UNIQUE (run_id)
);

CREATE TABLE IF NOT EXISTS community.topics (
    id            BIGSERIAL PRIMARY KEY,
    slug          TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    description   TEXT,
    sort_order    INT NOT NULL DEFAULT 0,
    hidden_at     TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS community.posts (
    id               BIGSERIAL PRIMARY KEY,
    topic_id         BIGINT NOT NULL REFERENCES community.topics(id),
    author_id        BIGINT NOT NULL REFERENCES auth.users(id),
    title            TEXT NOT NULL,
    slug             TEXT NOT NULL,
    body             TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by       BIGINT REFERENCES auth.users(id) ON DELETE SET NULL,
    deleted_at       TIMESTAMPTZ,
    deleted_by       BIGINT REFERENCES auth.users(id) ON DELETE SET NULL,
    deletion_reason  TEXT,
    deletion_note    TEXT,
    pin_order        SMALLINT,
    CONSTRAINT community_posts_deletion_reason_check
        CHECK (deletion_reason IN ('spam', 'harassment', 'inappropriate', 'private_info', 'off_topic', 'other')),
    CONSTRAINT community_posts_pin_order_check
        CHECK (pin_order IS NULL OR pin_order BETWEEN 1 AND 3)
);

CREATE TABLE IF NOT EXISTS community.comments (
    id            BIGSERIAL PRIMARY KEY,
    post_id       BIGINT NOT NULL REFERENCES community.posts(id),
    author_id     BIGINT NOT NULL REFERENCES auth.users(id),
    body          TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by    BIGINT REFERENCES auth.users(id) ON DELETE SET NULL,
    deleted_at    TIMESTAMPTZ,
    deleted_by    BIGINT REFERENCES auth.users(id) ON DELETE SET NULL,
    deletion_reason TEXT,
    deletion_note   TEXT,
    CONSTRAINT community_comments_deletion_reason_check
        CHECK (deletion_reason IN ('spam', 'harassment', 'inappropriate', 'private_info', 'off_topic', 'other'))
);

CREATE TABLE IF NOT EXISTS community.post_votes (
    post_id     BIGINT NOT NULL REFERENCES community.posts(id),
    user_id     BIGINT NOT NULL REFERENCES auth.users(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (post_id, user_id)
);

CREATE TABLE IF NOT EXISTS community.comment_votes (
    comment_id  BIGINT NOT NULL REFERENCES community.comments(id),
    user_id     BIGINT NOT NULL REFERENCES auth.users(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (comment_id, user_id)
);

CREATE TABLE IF NOT EXISTS community.help_categories (
    id            BIGSERIAL PRIMARY KEY,
    slug          TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    description   TEXT,
    parent_id     BIGINT REFERENCES community.help_categories(id),
    sort_order    INT NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS community.help_articles (
    id                   BIGSERIAL PRIMARY KEY,
    category_id          BIGINT NOT NULL REFERENCES community.help_categories(id),
    slug                 TEXT NOT NULL,
    title                TEXT NOT NULL,
    body                 TEXT NOT NULL,
    author_label         TEXT NOT NULL,
    helpful_count        INT NOT NULL DEFAULT 0,
    total_feedback_count INT NOT NULL DEFAULT 0,
    read_minutes         INT NOT NULL DEFAULT 1,
    published_at         TIMESTAMPTZ NOT NULL,
    is_promoted          BOOLEAN NOT NULL DEFAULT FALSE,
    sort_order           INT NOT NULL DEFAULT 0,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (category_id, slug)
);

CREATE TABLE IF NOT EXISTS community.challenge_points (
    user_id         BIGINT NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
    et_date         DATE NOT NULL,
    points_raw      NUMERIC(14,4) NOT NULL,
    formula_version TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, et_date)
);

CREATE OR REPLACE FUNCTION community.challenge_points_append_only_fn()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'challenge_points là append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS challenge_points_append_only ON community.challenge_points;
CREATE TRIGGER challenge_points_append_only
    BEFORE UPDATE OR DELETE ON community.challenge_points
    FOR EACH ROW
    EXECUTE FUNCTION community.challenge_points_append_only_fn();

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

CREATE TABLE IF NOT EXISTS pool.member (
    alpha_id          BIGINT PRIMARY KEY REFERENCES research.alpha(id) ON DELETE CASCADE,
    mu                DOUBLE PRECISION,
    sigma             DOUBLE PRECISION,
    tuw_alpha         DOUBLE PRECISION,
    beta              DOUBLE PRECISION,
    mu0               DOUBLE PRECISION,
    sigma0            DOUBLE PRECISION,
    delta             DOUBLE PRECISION,
    h                 DOUBLE PRECISION,
    use_residual      BOOLEAN,
    admitted_on       DATE NOT NULL,
    frozen_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    left_on           DATE,
    left_reason       JSONB
);

CREATE TABLE IF NOT EXISTS pool.stop_param_history (
    alpha_id          BIGINT NOT NULL REFERENCES pool.member(alpha_id),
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
    CONSTRAINT stop_param_history_pkey PRIMARY KEY (alpha_id, frozen_at)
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
    weight            DOUBLE PRECISION,
    PRIMARY KEY (alpha_id, trade_date)
);

CREATE TABLE IF NOT EXISTS pool.alpha_tracking (
    alpha_id       BIGINT NOT NULL REFERENCES pool.member(alpha_id),
    trade_date     DATE NOT NULL REFERENCES pool.night(trade_date),
    daily_pnl      NUMERIC(20,8),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (alpha_id, trade_date)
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
    rank_score       DOUBLE PRECISION,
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

CREATE TABLE IF NOT EXISTS pool.mega_alpha_input (
    trade_date        DATE NOT NULL REFERENCES pool.mega_alpha_run(trade_date) ON DELETE CASCADE,
    alpha_id          BIGINT NOT NULL,
    os_run_id         BIGINT,
    PRIMARY KEY (trade_date, alpha_id),
    CONSTRAINT mega_alpha_input_member_fkey
        FOREIGN KEY (alpha_id) REFERENCES pool.member(alpha_id),
    CONSTRAINT mega_alpha_input_os_run_fkey
        FOREIGN KEY (os_run_id, alpha_id) REFERENCES research.alpha_runs(id, alpha_id)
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

CREATE TABLE IF NOT EXISTS community.support_requests (
    id               BIGSERIAL PRIMARY KEY,
    requester_id     BIGINT NOT NULL REFERENCES auth.users(id),
    subject          TEXT NOT NULL CHECK (char_length(subject) <= 255),
    description      TEXT NOT NULL,
    help_type        TEXT NOT NULL CHECK (help_type IN ('question', 'bug', 'feature')),
    category         TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'awaiting_reply', 'solved')),
    priority         TEXT CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
    assignee_id      BIGINT REFERENCES auth.users(id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_support_requests_requester_created
    ON community.support_requests (requester_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_support_requests_status
    ON community.support_requests (status);

CREATE TABLE IF NOT EXISTS community.support_request_comments (
    id         BIGSERIAL PRIMARY KEY,
    request_id BIGINT NOT NULL REFERENCES community.support_requests(id),
    author_id  BIGINT NOT NULL REFERENCES auth.users(id),
    body       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (id, request_id)
);

CREATE INDEX IF NOT EXISTS idx_support_request_comments_request_created
    ON community.support_request_comments (request_id, created_at);

CREATE TABLE IF NOT EXISTS community.support_request_attachments (
    id           BIGSERIAL PRIMARY KEY,
    request_id   BIGINT NOT NULL REFERENCES community.support_requests(id),
    comment_id   BIGINT,
    uploader_id  BIGINT NOT NULL REFERENCES auth.users(id),
    object_key   TEXT NOT NULL,
    filename     TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes   BIGINT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY (comment_id, request_id) REFERENCES community.support_request_comments (id, request_id)
);

CREATE INDEX IF NOT EXISTS idx_support_request_attachments_request_id
    ON community.support_request_attachments (request_id);

CREATE OR REPLACE VIEW research.alpha_state AS
WITH latest_sub AS (
    SELECT DISTINCT ON (alpha_id)
        id,
        alpha_id,
        stage,
        verdict,
        submitted_at,
        decided_at,
        updated_at
    FROM research.alpha_submission
    ORDER BY alpha_id, id DESC
),
manual_run AS (
    SELECT
        alpha_id,
        MAX(COALESCE(ended_at, created_at)) AS simulated_at
    FROM alpha_runs
    WHERE trigger_type = 'manual' AND status = 'success'
    GROUP BY alpha_id
)
SELECT
    a.id AS alpha_id,
    CASE
        WHEN m.alpha_id IS NOT NULL AND m.left_on IS NULL THEN 'live'
        WHEN sub.stage = 'os' AND sub.verdict IS NULL THEN 'os_testing'
        WHEN sub.stage = 'is' AND sub.verdict IS NULL THEN 'submitted'
        WHEN sub.verdict = 'rejected' THEN 'rejected'
        WHEN m.alpha_id IS NOT NULL AND m.left_on IS NOT NULL THEN 'decommissioned'
        WHEN mr.alpha_id IS NOT NULL THEN 'simulated'
        ELSE 'draft'
    END AS state,
    CASE
        WHEN m.alpha_id IS NOT NULL AND m.left_on IS NULL THEN
            COALESCE(m.frozen_at, m.admitted_on::timestamptz, sub.decided_at, sub.submitted_at, a.created_at)
        WHEN sub.stage = 'os' AND sub.verdict IS NULL THEN
            COALESCE(sub.updated_at, sub.submitted_at)
        WHEN sub.stage = 'is' AND sub.verdict IS NULL THEN
            sub.submitted_at
        WHEN sub.verdict = 'rejected' THEN
            COALESCE(sub.decided_at, sub.updated_at, sub.submitted_at)
        WHEN m.alpha_id IS NOT NULL AND m.left_on IS NOT NULL THEN
            COALESCE(m.left_on::timestamptz, sub.decided_at, sub.updated_at)
        WHEN mr.alpha_id IS NOT NULL THEN
            mr.simulated_at
        ELSE
            a.created_at
    END AS since,
    sub.id AS last_submission_id
FROM research.alpha a
LEFT JOIN latest_sub sub ON sub.alpha_id = a.id
LEFT JOIN pool.member m ON m.alpha_id = a.id
LEFT JOIN manual_run mr ON mr.alpha_id = a.id;


