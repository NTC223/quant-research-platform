CREATE SCHEMA IF NOT EXISTS research;
CREATE SCHEMA IF NOT EXISTS pool;
CREATE SCHEMA IF NOT EXISTS auth;
CREATE SCHEMA IF NOT EXISTS community;

CREATE TABLE pool.night (
    session_d date NOT NULL,
    trade_date date NOT NULL,
    state text NOT NULL,
    held boolean NOT NULL,
    held_reason text,
    filled_fields jsonb NOT NULL,
    timings jsonb NOT NULL,
    finalized_late boolean NOT NULL,
    updated_at timestamptz,
    PRIMARY KEY (session_d),
    UNIQUE (trade_date)
);

CREATE TABLE pool.mega_alpha_run (
    trade_date date NOT NULL,
    method text NOT NULL,
    filled_zero_days integer NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (trade_date),
    FOREIGN KEY (trade_date) REFERENCES pool.night (trade_date)
);

CREATE TABLE pool.mega_alpha_target (
    trade_date date NOT NULL,
    security_id text NOT NULL,
    target_dollar numeric NOT NULL,
    PRIMARY KEY (trade_date, security_id),
    FOREIGN KEY (trade_date) REFERENCES pool.mega_alpha_run (trade_date)
);

CREATE TABLE pool.mega_alpha_tracking (
    trade_date date NOT NULL,
    daily_pnl numeric,
    PRIMARY KEY (trade_date),
    FOREIGN KEY (trade_date) REFERENCES pool.night (trade_date)
);

CREATE TABLE auth.users (
    id bigint NOT NULL,
    username text NOT NULL,
    email text NOT NULL,
    is_active boolean NOT NULL,
    email_verified boolean NOT NULL,
    keycloak_id text,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (username),
    UNIQUE (email),
    UNIQUE (keycloak_id)
);

CREATE TABLE auth.user_profiles (
    user_id bigint NOT NULL,
    first_name text,
    last_name text,
    legal_name text,
    phone text,
    sms_consent boolean NOT NULL,
    gender text,
    photo_url text,
    show_photo boolean NOT NULL,
    show_name boolean NOT NULL,
    country text,
    city text,
    university text,
    degree text,
    graduation_year integer,
    major text,
    gpa numeric,
    max_gpa numeric,
    is_stem boolean,
    is_employed boolean,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (user_id),
    FOREIGN KEY (user_id) REFERENCES auth.users (id)
);

CREATE TABLE auth.web_staff (
    user_id bigint NOT NULL,
    role text NOT NULL,
    granted_by bigint,
    granted_at timestamptz NOT NULL,
    revoked_at timestamptz,
    revoked_by bigint,
    PRIMARY KEY (user_id),
    FOREIGN KEY (user_id) REFERENCES auth.users (id),
    FOREIGN KEY (granted_by) REFERENCES auth.users (id),
    FOREIGN KEY (revoked_by) REFERENCES auth.users (id)
);

CREATE TABLE auth.web_staff_audit (
    id bigint NOT NULL,
    actor_user_id bigint,
    actor_kind text NOT NULL,
    action text NOT NULL,
    target_type text NOT NULL,
    target_id bigint,
    before jsonb,
    after jsonb,
    reason text,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (actor_user_id) REFERENCES auth.users (id)
);

CREATE TABLE community.topics (
    id bigint NOT NULL,
    slug text NOT NULL,
    name text NOT NULL,
    description text,
    sort_order integer NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (slug)
);

CREATE TABLE community.posts (
    id bigint NOT NULL,
    topic_id bigint NOT NULL,
    author_id bigint NOT NULL,
    title text NOT NULL,
    slug text NOT NULL,
    body text NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by bigint,
    deleted_at timestamptz,
    deleted_by bigint,
    deletion_reason text,
    deletion_note text,
    PRIMARY KEY (id),
    FOREIGN KEY (topic_id) REFERENCES community.topics (id),
    FOREIGN KEY (author_id) REFERENCES auth.users (id),
    FOREIGN KEY (updated_by) REFERENCES auth.users (id),
    FOREIGN KEY (deleted_by) REFERENCES auth.users (id)
);

CREATE TABLE community.post_votes (
    post_id bigint NOT NULL,
    user_id bigint NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (post_id, user_id),
    FOREIGN KEY (post_id) REFERENCES community.posts (id),
    FOREIGN KEY (user_id) REFERENCES auth.users (id)
);

CREATE TABLE community.comments (
    id bigint NOT NULL,
    post_id bigint NOT NULL,
    author_id bigint NOT NULL,
    body text NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by bigint,
    deleted_at timestamptz,
    deleted_by bigint,
    deletion_reason text,
    deletion_note text,
    PRIMARY KEY (id),
    FOREIGN KEY (post_id) REFERENCES community.posts (id),
    FOREIGN KEY (author_id) REFERENCES auth.users (id),
    FOREIGN KEY (updated_by) REFERENCES auth.users (id),
    FOREIGN KEY (deleted_by) REFERENCES auth.users (id)
);

CREATE TABLE community.comment_votes (
    comment_id bigint NOT NULL,
    user_id bigint NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (comment_id, user_id),
    FOREIGN KEY (comment_id) REFERENCES community.comments (id),
    FOREIGN KEY (user_id) REFERENCES auth.users (id)
);

CREATE TABLE community.challenge_points (
    id bigint NOT NULL,
    user_id bigint NOT NULL,
    et_date date NOT NULL,
    points_raw numeric NOT NULL,
    formula_version text NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (user_id, et_date, formula_version),
    FOREIGN KEY (user_id) REFERENCES auth.users (id)
);

CREATE TABLE community.help_categories (
    id bigint NOT NULL,
    slug text NOT NULL,
    name text NOT NULL,
    description text,
    parent_id bigint,
    sort_order integer NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (slug),
    FOREIGN KEY (parent_id) REFERENCES community.help_categories (id)
);

CREATE TABLE community.help_articles (
    id bigint NOT NULL,
    category_id bigint NOT NULL,
    slug text NOT NULL,
    title text NOT NULL,
    body text NOT NULL,
    author_label text NOT NULL,
    helpful_count integer NOT NULL,
    total_feedback_count integer NOT NULL,
    read_minutes integer NOT NULL,
    published_at timestamptz NOT NULL,
    is_promoted boolean NOT NULL,
    sort_order integer NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (category_id, slug),
    FOREIGN KEY (category_id) REFERENCES community.help_categories (id)
);

CREATE TABLE community.support_requests (
    id bigint NOT NULL,
    requester_id bigint NOT NULL,
    subject text NOT NULL,
    description text NOT NULL,
    help_type text NOT NULL,
    category text NOT NULL,
    status text NOT NULL,
    priority text,
    assignee_id bigint,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (requester_id) REFERENCES auth.users (id),
    FOREIGN KEY (assignee_id) REFERENCES auth.users (id)
);

CREATE TABLE community.support_request_comments (
    id bigint NOT NULL,
    request_id bigint NOT NULL,
    author_id bigint NOT NULL,
    body text NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (request_id) REFERENCES community.support_requests (id),
    FOREIGN KEY (author_id) REFERENCES auth.users (id)
);

CREATE TABLE community.support_request_attachments (
    id bigint NOT NULL,
    request_id bigint NOT NULL,
    comment_id bigint,
    uploader_id bigint NOT NULL,
    object_key text NOT NULL,
    filename text NOT NULL,
    content_type text NOT NULL,
    size_bytes bigint NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (request_id) REFERENCES community.support_requests (id),
    FOREIGN KEY (comment_id) REFERENCES community.support_request_comments (id),
    FOREIGN KEY (uploader_id) REFERENCES auth.users (id)
);

CREATE TABLE research.alpha (
    id bigint NOT NULL,
    user_id bigint NOT NULL,
    name text,
    tags text[],
    expression text NOT NULL,
    compiled_artifact jsonb NOT NULL,
    settings jsonb NOT NULL,
    expression_hash text NOT NULL,
    settings_hash text NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    deleted_at timestamptz,
    PRIMARY KEY (id),
    UNIQUE (user_id, expression_hash, settings_hash),
    FOREIGN KEY (user_id) REFERENCES auth.users (id)
);

CREATE TABLE research.alpha_runs (
    id bigint NOT NULL,
    alpha_id bigint NOT NULL,
    job_id uuid,
    trigger_type text NOT NULL,
    status text NOT NULL,
    started_at timestamptz,
    ended_at timestamptz,
    error_msg text,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    source_snapshot_ids jsonb,
    data_build_id text,
    dsl_version text,
    operator_registry_version text,
    catalog_version text,
    anchor_date date,
    portfolio_rule_version text NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (alpha_id) REFERENCES research.alpha (id)
);

CREATE TABLE research.alpha_health (
    id bigint NOT NULL,
    run_id bigint NOT NULL,
    cpu_usage_pct numeric,
    ram_usage_mb numeric,
    recorded_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (run_id) REFERENCES research.alpha_runs (id)
);

CREATE TABLE research.run_result (
    run_id bigint NOT NULL,
    sharpe numeric,
    margin numeric,
    mdd numeric,
    hitrate numeric,
    returns numeric,
    volatility numeric,
    turnover numeric,
    total_trades integer,
    equity_curve jsonb,
    daily_returns jsonb,
    positions jsonb,
    fitness numeric,
    subuniverse_sharpe numeric,
    train_test_metrics jsonb,
    yearly_metrics jsonb,
    weight_distribution jsonb,
    is_gate jsonb,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (run_id),
    FOREIGN KEY (run_id) REFERENCES research.alpha_runs (id)
);

CREATE TABLE research.self_correlation_check (
    id bigint NOT NULL,
    run_id bigint NOT NULL,
    request_id uuid NOT NULL,
    checked_at timestamptz NOT NULL,
    max_corr float8,
    min_corr float8,
    against_alpha_id bigint,
    correlated_alphas jsonb,
    passed boolean,
    error text,
    PRIMARY KEY (id),
    FOREIGN KEY (run_id) REFERENCES research.alpha_runs (id),
    FOREIGN KEY (against_alpha_id) REFERENCES research.alpha (id)
);

CREATE TABLE pool.night_run (
    session_d date NOT NULL,
    run_no integer NOT NULL,
    kind text NOT NULL,
    build_id text,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (session_d, run_no),
    FOREIGN KEY (session_d) REFERENCES pool.night (session_d)
);

CREATE TABLE pool.night_batch (
    session_d date NOT NULL,
    run_no integer NOT NULL,
    batch_no integer NOT NULL,
    est_ram_gb float8 NOT NULL,
    tail_rows jsonb NOT NULL,
    state text NOT NULL,
    drafts_written integer,
    finished_at timestamptz,
    error text,
    PRIMARY KEY (session_d, run_no, batch_no),
    FOREIGN KEY (session_d, run_no) REFERENCES pool.night_run (session_d, run_no)
);

CREATE TABLE pool.member (
    alpha_id bigint NOT NULL,
    mu float8,
    sigma float8,
    tuw_alpha float8,
    beta float8,
    mu0 float8,
    sigma0 float8,
    delta float8,
    h float8,
    use_residual boolean,
    admitted_on date NOT NULL,
    frozen_at timestamptz NOT NULL,
    left_on date,
    left_reason jsonb,
    PRIMARY KEY (alpha_id),
    FOREIGN KEY (alpha_id) REFERENCES research.alpha (id)
);

CREATE TABLE pool.alpha_target (
    alpha_id bigint NOT NULL,
    trade_date date NOT NULL,
    holdings jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    weight numeric,
    PRIMARY KEY (alpha_id, trade_date),
    FOREIGN KEY (alpha_id) REFERENCES pool.member (alpha_id),
    FOREIGN KEY (trade_date) REFERENCES pool.night (trade_date)
);

CREATE TABLE pool.alpha_tracking (
    alpha_id bigint NOT NULL,
    trade_date date NOT NULL,
    daily_pnl numeric,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (alpha_id, trade_date),
    FOREIGN KEY (alpha_id, trade_date) REFERENCES pool.alpha_target (alpha_id, trade_date)
);

CREATE TABLE pool.alpha_cusum (
    alpha_id bigint NOT NULL,
    trade_date date NOT NULL,
    s float8 NOT NULL,
    PRIMARY KEY (alpha_id, trade_date),
    FOREIGN KEY (alpha_id, trade_date) REFERENCES pool.alpha_tracking (alpha_id, trade_date)
);

CREATE TABLE pool.alpha_ranking (
    alpha_id bigint NOT NULL,
    trade_date date NOT NULL,
    rank_score numeric,
    rank_status text NOT NULL,
    created_at timestamptz NOT NULL,
    backfilled_days integer,
    PRIMARY KEY (alpha_id, trade_date),
    FOREIGN KEY (alpha_id) REFERENCES pool.member (alpha_id),
    FOREIGN KEY (trade_date) REFERENCES pool.night (trade_date)
);

CREATE TABLE research.alpha_submission (
    id bigint NOT NULL,
    alpha_id bigint NOT NULL,
    submitted_at timestamptz NOT NULL,
    job_id uuid NOT NULL,
    is_run_id bigint NOT NULL,
    os_run_id bigint,
    stage text NOT NULL,
    verdict text,
    reason jsonb,
    decided_at timestamptz,
    PRIMARY KEY (id),
    FOREIGN KEY (alpha_id) REFERENCES research.alpha (id),
    FOREIGN KEY (is_run_id) REFERENCES research.alpha_runs (id),
    FOREIGN KEY (os_run_id) REFERENCES research.alpha_runs (id)
);

CREATE TABLE pool.night_batch_alpha (
    session_d date NOT NULL,
    run_no integer NOT NULL,
    batch_no integer NOT NULL,
    alpha_id bigint NOT NULL,
    PRIMARY KEY (session_d, run_no, batch_no, alpha_id),
    FOREIGN KEY (session_d, run_no, batch_no) REFERENCES pool.night_batch (session_d, run_no, batch_no),
    FOREIGN KEY (alpha_id) REFERENCES pool.member (alpha_id)
);

CREATE TABLE pool.night_batch_node (
    session_d date NOT NULL,
    run_no integer NOT NULL,
    batch_no integer NOT NULL,
    node_id text NOT NULL,
    PRIMARY KEY (session_d, run_no, batch_no, node_id),
    FOREIGN KEY (session_d, run_no, batch_no) REFERENCES pool.night_batch (session_d, run_no, batch_no)
);

CREATE TABLE pool.night_node (
    session_d date NOT NULL,
    node_id text NOT NULL,
    state text NOT NULL,
    waiting_on jsonb NOT NULL,
    error text,
    run_no integer NOT NULL,
    batch_no integer,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (session_d, node_id),
    FOREIGN KEY (session_d, run_no) REFERENCES pool.night_run (session_d, run_no)
);

CREATE TABLE pool.night_alpha (
    session_d date NOT NULL,
    alpha_id bigint NOT NULL,
    skipped_est_ram_gb float8,
    PRIMARY KEY (session_d, alpha_id),
    FOREIGN KEY (session_d) REFERENCES pool.night (session_d),
    FOREIGN KEY (alpha_id) REFERENCES pool.member (alpha_id)
);
