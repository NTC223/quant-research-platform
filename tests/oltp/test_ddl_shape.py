import os
import subprocess

import asyncpg
import pytest


def psql(sql: str, db: str | None = None) -> str:
    if db is None:
        db = os.environ.get("DDL_CHECK_DB", "ddl_check")
    container = os.environ.get("POSTGRES_CONTAINER", "postgres")
    out = subprocess.run(
        ["docker", "exec", container, "psql", "-U", "alpha", "-d", db, "-tAc", sql],
        capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()


def column(table: str, col: str, schema: str = "research") -> tuple[str, str]:
    row = psql(
        "select data_type || '|' || is_nullable from information_schema.columns "
        f"where table_schema='{schema}' and table_name='{table}' and column_name='{col}'"
    )
    assert row, f"cột {table}.{col} không tồn tại"
    dtype, nullable = row.split("|")
    return dtype, nullable


def test_four_schemas_exist():
    got = psql(
        "select string_agg(nspname, ',' order by nspname) "
        "from pg_namespace where nspname in ('research','pool','auth','community')"
    )
    assert got == "auth,community,pool,research"


def test_alpha_table():
    expected_cols = {
        "id", "user_id", "name", "expression", "compiled_artifact",
        "settings", "created_at", "updated_at"
    }
    rows = psql(
        "select column_name from information_schema.columns "
        "where table_schema = 'research' and table_name = 'alpha'"
    ).strip().splitlines()
    actual_cols = {r.strip() for r in rows if r.strip()}
    assert actual_cols == expected_cols, f"Columns mismatch: {actual_cols} != {expected_cols}"

    tag_table = psql(
        "select table_name from information_schema.tables "
        "where table_schema = 'research' and table_name = 'alpha_tag'"
    ).strip()
    assert tag_table == "alpha_tag"

    gone_tables = psql(
        "select count(*) from information_schema.tables "
        "where table_name in ('alphas', 'alphas_version')"
    ).strip()
    assert gone_tables == "0"

    version_id_cols = psql(
        "select count(*) from information_schema.columns "
        "where column_name = 'version_id'"
    ).strip()
    assert version_id_cols == "0"


ALPHA_SUBMISSION_EXPECTED_COLUMNS = {
    "id", "alpha_id", "submitted_at", "job_id", "is_run_id", "os_run_id",
    "stage", "verdict", "reason", "decided_at", "last_error", "updated_at",
    "os_deferred_since",
}


def test_alpha_submission_columns():
    cols = psql(
        "select string_agg(column_name, ',' order by ordinal_position) "
        "from information_schema.columns "
        "where table_schema='research' and table_name='alpha_submission'"
    )
    col_set = set(cols.split(","))
    assert col_set == ALPHA_SUBMISSION_EXPECTED_COLUMNS, (
        f"Cột alpha_submission lệch: thừa {col_set - ALPHA_SUBMISSION_EXPECTED_COLUMNS}, "
        f"thiếu {ALPHA_SUBMISSION_EXPECTED_COLUMNS - col_set}"
    )


def test_alpha_submission_constraints():
    pk = psql(
        "select a.attname from pg_index i "
        "join pg_attribute a on a.attrelid = i.indrelid and a.attnum = any(i.indkey) "
        "where i.indrelid = 'research.alpha_submission'::regclass and i.indisprimary"
    )
    assert pk == "id"
    u_job = psql(
        "select count(*) from pg_constraint "
        "where conrelid='research.alpha_submission'::regclass and contype='u' "
        "and pg_get_constraintdef(oid) like '%job_id%'"
    )
    assert u_job == "1", "thiếu UNIQUE (job_id) trên alpha_submission"
    u_os = psql(
        "select count(*) from pg_constraint "
        "where conrelid='research.alpha_submission'::regclass and contype='u' "
        "and pg_get_constraintdef(oid) like '%os_run_id%'"
    )
    assert u_os == "1", "thiếu UNIQUE (os_run_id) trên alpha_submission"


def test_alpha_legacy_state_deleted():
    count = psql(
        "select count(*) from information_schema.tables "
        "where table_schema in ('research', 'pool', 'public') and table_name='alpha_legacy_state'"
    )
    assert count == "0", "Bảng alpha_legacy_state phải bị xoá"


def test_alpha_state_view_columns():
    cols = psql(
        "select string_agg(column_name, ',' order by ordinal_position) "
        "from information_schema.columns "
        "where table_schema='research' and table_name='alpha_state'"
    )
    col_set = set(cols.split(","))
    expected = {"alpha_id", "state", "since", "last_submission_id"}
    assert col_set == expected, (
        f"Cột view alpha_state lệch: thừa {col_set - expected}, thiếu {expected - col_set}"
    )


def test_alpha_runs_has_job_id_unique():
    assert column("alpha_runs", "job_id")[0] == "uuid"
    con = psql(
        "select count(*) from pg_constraint "
        "where conrelid='research.alpha_runs'::regclass and contype='u' "
        "and pg_get_constraintdef(oid) like '%job_id%'"
    )
    assert con == "1", "thiếu UNIQUE(job_id) -- khoá idempotency của B1 §4.4"


def test_alpha_runs_validation_result_dropped():
    cnt = psql(
        "select count(*) from information_schema.columns "
        "where table_schema='research' and table_name='alpha_runs' and column_name='validation_result'"
    )
    assert cnt == "0", "validation_result phải bị DROP khỏi alpha_runs"


def test_alpha_runs_trigger_type_accepts_os_validation():
    row = psql(
        "select pg_get_constraintdef(oid) from pg_constraint "
        "where conrelid='research.alpha_runs'::regclass and contype='c' "
        "and pg_get_constraintdef(oid) like '%trigger_type%'"
    )
    for value in ("manual", "os_validation", "rule_resim", "schedule"):
        assert value in row, f"CHECK trigger_type thiếu '{value}'"
    assert "event" not in row, "trigger_type không còn 'event'"


def test_alpha_submission_index_exists():
    defs = psql(
        "select coalesce(string_agg(indexdef, ' '), '') from pg_indexes "
        "where schemaname='research' and tablename='alpha_submission'"
    )
    assert "idx_alpha_submission_alpha_id" in defs


RUN_RESULT_EXPECTED_COLUMNS = {
    "run_id", "sharpe", "margin", "mdd", "hitrate", "returns",
    "volatility", "turnover", "daily_returns", "positions",
    "fitness", "subuniverse_sharpe", "train_test_metrics",
    "yearly_metrics", "weight_distribution", "is_gate", "created_at",
}


def test_run_result_columns():
    assert psql(
        "select count(*) from information_schema.tables "
        "where table_schema = 'research' and table_name = 'backtest_info'"
    ) == "0", "bảng backtest_info không được còn tồn tại"

    cols_str = psql(
        "select string_agg(column_name, ',') from information_schema.columns "
        "where table_schema = 'research' and table_name = 'run_result'"
    )
    actual_cols = set(cols_str.split(",")) if cols_str else set()
    assert actual_cols == RUN_RESULT_EXPECTED_COLUMNS, (
        f"Cột run_result không khớp DDL đích: thừa={actual_cols - RUN_RESULT_EXPECTED_COLUMNS}, "
        f"thiếu={RUN_RESULT_EXPECTED_COLUMNS - actual_cols}"
    )

    pk = psql(
        "select a.attname from pg_index i "
        "join pg_attribute a on a.attrelid = i.indrelid and a.attnum = any(i.indkey) "
        "where i.indrelid = 'research.run_result'::regclass and i.indisprimary"
    )
    assert pk == "run_id"

    assert "is_gate_pass" not in actual_cols
    assert "fitness_rating" not in actual_cols
    assert "version_id" not in actual_cols
    assert "id" not in actual_cols
    assert "equity_curve" not in actual_cols
    assert "total_trades" not in actual_cols
    for null_col in ("profit", "calmar", "max_corr", "mean_corr", "avg_trade_duration",
                     "execution_time_seconds", "two_year_sharpe"):
        assert null_col not in actual_cols


RUN_RESULT_SPEC_COLUMNS = [
    ("run_id", "bigint", "NO"),
    ("sharpe", "numeric", "YES"),
    ("margin", "numeric", "YES"),
    ("mdd", "numeric", "YES"),
    ("hitrate", "numeric", "YES"),
    ("returns", "numeric", "YES"),
    ("volatility", "numeric", "YES"),
    ("turnover", "numeric", "YES"),
    ("daily_returns", "jsonb", "YES"),
    ("positions", "jsonb", "YES"),
    ("fitness", "numeric", "YES"),
    ("subuniverse_sharpe", "numeric", "YES"),
    ("train_test_metrics", "jsonb", "YES"),
    ("yearly_metrics", "jsonb", "YES"),
    ("weight_distribution", "jsonb", "YES"),
    ("is_gate", "jsonb", "YES"),
    ("created_at", "timestamp with time zone", "NO"),
]


@pytest.mark.parametrize("col,dtype,nullable", RUN_RESULT_SPEC_COLUMNS)
def test_run_result_has_spec_columns(col, dtype, nullable):
    got_dtype, got_nullable = column("run_result", col)
    assert got_dtype == dtype, f"{col} data_type={got_dtype}, expected {dtype}"
    assert got_nullable == nullable, f"{col} is_nullable={got_nullable}, expected {nullable}"


def test_self_correlation_check_shape():
    cols_str = psql(
        "select string_agg(column_name, ',') from information_schema.columns "
        "where table_schema = 'research' and table_name = 'self_correlation_check'"
    )
    actual_cols = set(cols_str.split(",")) if cols_str else set()
    expected_cols = {
        "id", "run_id", "request_id", "checked_at", "max_corr", "min_corr",
        "against_alpha_id", "correlated_alphas", "passed", "error",
    }
    assert actual_cols == expected_cols

    uq = psql(
        "select count(*) from pg_constraint "
        "where conrelid = 'research.self_correlation_check'::regclass and contype = 'u' "
        "and pg_get_constraintdef(oid) like '%(request_id)%'"
    )
    assert uq == "1"


def test_alpha_runs_has_reproducibility_columns():
    for col, dtype in [
        ("source_snapshot_ids", "jsonb"),
        ("data_build_id", "text"),
        ("dsl_version", "text"),
        ("operator_registry_version", "text"),
        ("catalog_version", "text"),
        ("anchor_date", "date"),
    ]:
        assert column("alpha_runs", col)[0] == dtype


def test_run_result_in_toast_candidates():
    src = open("infra/postgres/init/research/05_compression.sql").read()
    array_start = src.index("candidates TEXT[]")
    array_end = src.index("];", array_start)
    assert "'research.run_result'" in src[array_start:array_end], \
        "'research.run_result' không nằm trong mảng candidates"


def test_alpha_runs_columns():
    cols = psql(
        "select string_agg(column_name, ',' order by ordinal_position) "
        "from information_schema.columns "
        "where table_schema='research' and table_name='alpha_runs'"
    )
    col_set = set(cols.split(","))
    expected = {
        "id", "alpha_id", "job_id", "trigger_type", "status",
        "started_at", "ended_at", "error_msg", "created_at", "updated_at",
        "source_snapshot_ids", "data_build_id", "dsl_version",
        "operator_registry_version", "catalog_version", "anchor_date",
        "portfolio_rule_version",
    }
    assert col_set == expected, f"Cột alpha_runs lệch: thừa {col_set - expected}, thiếu {expected - col_set}"


CHALLENGE_POINTS_COLUMNS = [
    ("user_id", "bigint", "NO"),
    ("et_date", "date", "NO"),
    ("points_raw", "numeric", "NO"),
    ("formula_version", "text", "NO"),
    ("created_at", "timestamp with time zone", "NO"),
]


@pytest.mark.parametrize("col,dtype,nullable", CHALLENGE_POINTS_COLUMNS)
def test_challenge_points_columns(col, dtype, nullable):
    assert column("challenge_points", col, schema="community") == (dtype, nullable)


def test_challenge_points_primary_key():
    con = psql(
        "select pg_get_constraintdef(oid) from pg_constraint "
        "where conrelid='community.challenge_points'::regclass and contype='p'"
    )
    assert "(user_id, et_date)" in con


def test_challenge_points_append_only_trigger():
    trig = psql(
        "select tgname from pg_trigger "
        "where tgrelid = 'community.challenge_points'::regclass "
        "and tgname = 'challenge_points_append_only'"
    )
    assert trig == "challenge_points_append_only"


def test_pool_dates():
    cols = psql(
        "select column_name from information_schema.columns "
        "where table_schema = 'pool' and column_name in ('run_date', 'session_date', 'datetime', 'order_dollar')"
    )
    assert cols == ""


def test_no_array_columns_in_pool():
    cols = psql(
        "select table_name || '.' || column_name from information_schema.columns "
        "where table_schema = 'pool' and data_type = 'ARRAY'"
    )
    assert cols == ""


MEGA_ALPHA_RUN_COLUMNS = [
    ("trade_date", "date", "NO"),
    ("method", "text", "NO"),
    ("filled_zero_days", "integer", "NO"),
    ("created_at", "timestamp with time zone", "NO"),
]


@pytest.mark.parametrize("col,dtype,nullable", MEGA_ALPHA_RUN_COLUMNS)
def test_mega_alpha_run_columns(col, dtype, nullable):
    assert column("mega_alpha_run", col, schema="pool") == (dtype, nullable)


MEGA_ALPHA_TARGET_COLUMNS = [
    ("trade_date", "date", "NO"),
    ("security_id", "text", "NO"),
    ("target_dollar", "numeric", "NO"),
]


@pytest.mark.parametrize("col,dtype,nullable", MEGA_ALPHA_TARGET_COLUMNS)
def test_mega_alpha_target_columns(col, dtype, nullable):
    assert column("mega_alpha_target", col, schema="pool") == (dtype, nullable)


MEGA_ALPHA_TRACKING_COLUMNS = [
    ("trade_date", "date", "NO"),
    ("daily_pnl", "numeric", "YES"),
]


@pytest.mark.parametrize("col,dtype,nullable", MEGA_ALPHA_TRACKING_COLUMNS)
def test_mega_alpha_tracking_columns(col, dtype, nullable):
    assert column("mega_alpha_tracking", col, schema="pool") == (dtype, nullable)


POOL_MEMBER_COLUMNS = [
    ("alpha_id", "bigint", "NO"),
    ("mu", "double precision", "YES"),
    ("sigma", "double precision", "YES"),
    ("tuw_alpha", "double precision", "YES"),
    ("beta", "double precision", "YES"),
    ("mu0", "double precision", "YES"),
    ("sigma0", "double precision", "YES"),
    ("delta", "double precision", "YES"),
    ("h", "double precision", "YES"),
    ("use_residual", "boolean", "YES"),
    ("admitted_on", "date", "NO"),
    ("frozen_at", "timestamp with time zone", "NO"),
    ("left_on", "date", "YES"),
    ("left_reason", "jsonb", "YES"),
]


@pytest.mark.parametrize("col,dtype,nullable", POOL_MEMBER_COLUMNS)
def test_pool_member_columns(col, dtype, nullable):
    assert column("member", col, schema="pool") == (dtype, nullable)


POOL_ALPHA_CUSUM_COLUMNS = [
    ("alpha_id", "bigint", "NO"),
    ("trade_date", "date", "NO"),
    ("s", "double precision", "NO"),
]


@pytest.mark.parametrize("col,dtype,nullable", POOL_ALPHA_CUSUM_COLUMNS)
def test_pool_alpha_cusum_columns(col, dtype, nullable):
    assert column("alpha_cusum", col, schema="pool") == (dtype, nullable)


POOL_ALPHA_TARGET_COLUMNS = [
    ("alpha_id", "bigint", "NO"),
    ("trade_date", "date", "NO"),
    ("holdings", "jsonb", "NO"),
    ("created_at", "timestamp with time zone", "NO"),
    ("weight", "double precision", "YES"),
]


@pytest.mark.parametrize("col,dtype,nullable", POOL_ALPHA_TARGET_COLUMNS)
def test_pool_alpha_target_columns(col, dtype, nullable):
    assert column("alpha_target", col, schema="pool") == (dtype, nullable)


def test_pool_alpha_target_trade_date_index():
    defs = psql(
        "select coalesce(string_agg(indexdef, ' '), '') from pg_indexes "
        "where schemaname='pool' and tablename='alpha_target'"
    )
    normalized = defs.replace('"', "")
    assert "idx_pool_alpha_target_trade_date" in normalized


POOL_NIGHT_COLUMNS = [
    ("session_d", "date", "NO"),
    ("trade_date", "date", "NO"),
    ("state", "text", "NO"),
    ("held", "boolean", "NO"),
    ("held_reason", "text", "YES"),
    ("filled_fields", "jsonb", "NO"),
    ("timings", "jsonb", "NO"),
    ("finalized_late", "boolean", "NO"),
    ("updated_at", "timestamp with time zone", "NO"),
]


@pytest.mark.parametrize("col,dtype,nullable", POOL_NIGHT_COLUMNS)
def test_pool_night_columns(col, dtype, nullable):
    assert column("night", col, schema="pool") == (dtype, nullable)


POOL_NIGHT_BATCH_COLUMNS = [
    ("session_d", "date", "NO"),
    ("run_no", "integer", "NO"),
    ("batch_no", "integer", "NO"),
    ("est_ram_gb", "double precision", "NO"),
    ("tail_rows", "jsonb", "NO"),
    ("state", "text", "NO"),
    ("drafts_written", "integer", "YES"),
    ("finished_at", "timestamp with time zone", "YES"),
    ("error", "text", "YES"),
]


@pytest.mark.parametrize("col,dtype,nullable", POOL_NIGHT_BATCH_COLUMNS)
def test_pool_night_batch_columns(col, dtype, nullable):
    assert column("night_batch", col, schema="pool") == (dtype, nullable)


POOL_NIGHT_NODE_COLUMNS = [
    ("session_d", "date", "NO"),
    ("node_id", "text", "NO"),
    ("state", "text", "NO"),
    ("waiting_on", "jsonb", "NO"),
    ("error", "text", "YES"),
    ("run_no", "integer", "NO"),
    ("batch_no", "integer", "YES"),
    ("updated_at", "timestamp with time zone", "NO"),
]


@pytest.mark.parametrize("col,dtype,nullable", POOL_NIGHT_NODE_COLUMNS)
def test_pool_night_node_columns(col, dtype, nullable):
    assert column("night_node", col, schema="pool") == (dtype, nullable)


@pytest.mark.asyncio
async def test_pool_night_node_state_check():
    db = os.environ.get("DDL_CHECK_DB", "ddl_check")
    conn = await asyncpg.connect(f"postgresql://alpha:alpha_password@localhost:5432/{db}")
    try:
        tx = conn.transaction()
        await tx.start()
        try:
            await conn.execute(
                "INSERT INTO pool.night (session_d, trade_date, state) VALUES ('2026-10-30', '2026-10-31', 'open')"
            )
            await conn.execute(
                "INSERT INTO pool.night_run (session_d, run_no, kind) VALUES ('2026-10-30', 1, 'partial')"
            )
            for state in ("waiting", "computed", "failed", "not_run"):
                await conn.execute(
                    "INSERT INTO pool.night_node (session_d, node_id, state, run_no) "
                    "VALUES ('2026-10-30', $1, $1, 1)", state,
                )
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(
                    "INSERT INTO pool.night_node (session_d, node_id, state, run_no) "
                    "VALUES ('2026-10-30', 'x', 'bogus', 1)"
                )
        finally:
            await tx.rollback()
    finally:
        await conn.close()


AUTH_USERS_COLUMNS = {
    "id",
    "username",
    "email",
    "is_active",
    "email_verified",
    "keycloak_id",
    "created_at",
    "updated_at",
}


def test_auth_users_columns():
    rows = psql(
        "select column_name from information_schema.columns "
        "where table_schema = 'auth' and table_name = 'users'"
    )
    cols = set(rows.splitlines()) if rows else set()
    assert cols == AUTH_USERS_COLUMNS


def test_permission_tables_gone():
    rows = psql(
        "select table_schema || '.' || table_name from information_schema.tables "
        "where table_name in ('roles', 'permissions', 'role_permissions', 'user_roles', "
        "'api_tokens', 'login_sessions', 'login_history') "
        "and table_schema in ('research', 'pool', 'auth', 'community', 'public')"
    )
    assert rows == ""


@pytest.mark.asyncio
async def test_attachment_comment_same_request(conn):
    from app.db import users as users_repo

    u = await users_repo.create_user(
        conn, email="att_req@x.io", username="att_same_req_u", keycloak_id="att_k"
    )
    uid = u.id
    r1 = await conn.fetchval(
        "insert into support_requests (requester_id, subject, description, help_type, category) "
        "values ($1, 'r1', 'd1', 'bug', 'IQC') returning id",
        uid,
    )
    r2 = await conn.fetchval(
        "insert into support_requests (requester_id, subject, description, help_type, category) "
        "values ($1, 'r2', 'd2', 'bug', 'IQC') returning id",
        uid,
    )
    c1 = await conn.fetchval(
        "insert into support_request_comments (request_id, author_id, body) "
        "values ($1, $2, 'c1') returning id",
        r1, uid,
    )
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await conn.execute(
            "insert into support_request_attachments (request_id, comment_id, uploader_id, "
            "object_key, filename, content_type, size_bytes) "
            "values ($1, $2, $3, 'k', 'f.png', 'image/png', 10)",
            r2, c1, uid,
        )


DEAD_TABLES = (
    "masters", "master_metrics", "master_health",
    "artifacts", "artifacts_version", "artifacts_data", "artifact_health",
    "backtest_pos", "pos_live",
)


def test_dead_tables_gone():
    rows = psql(
        "select table_schema || '.' || table_name from information_schema.tables "
        f"where table_name in {DEAD_TABLES} "
        "and table_schema in ('research', 'pool', 'auth', 'community', 'public')"
    )
    assert rows == ""

    cols = psql(
        "select column_name from information_schema.columns "
        "where table_schema = 'research' and table_name = 'alphas_version' "
        "and column_name in ('symbol', 'timeframe', 'trading_asset', 'class_name', "
        "'image', 'files', 'cost', 'time_to_start', 'last_run_at')"
    )
    assert cols == ""

    audit_cols = psql(
        "select table_name || '.' || column_name from information_schema.columns "
        "where table_schema = 'research' "
        "and table_name in ('alphas', 'alphas_version', 'alpha_runs', 'backtest_info', 'run_result') "
        "and column_name in ('created_by', 'updated_by')"
    )
    assert audit_cols == ""

    kind = psql(
        "select relkind from pg_class "
        "where relname = 'alpha_health' and relnamespace = 'research'::regnamespace"
    )
    assert kind == "r"


def test_no_master_id():
    rows = psql(
        "select table_schema || '.' || table_name || '.' || column_name "
        "from information_schema.columns "
        "where table_schema in ('research', 'pool', 'auth', 'community') "
        "and column_name = 'master_id'"
    )
    assert rows == ""


def test_alpha_health_resource_columns():
    assert column("alpha_health", "cpu_seconds") == ("numeric", "YES")
    assert column("alpha_health", "wall_seconds") == ("numeric", "YES")
    assert column("alpha_health", "worker_id")[0] == "text"
    assert column("alpha_health", "outcome")[0] == "text"
    assert psql(
        "select numeric_precision || ',' || numeric_scale from information_schema.columns "
        "where table_schema='research' and table_name='alpha_health' and column_name in ('cpu_seconds','wall_seconds') "
        "group by 1"
    ) == "12,2"
    cons = psql("select string_agg(conname, ',' order by conname) from pg_constraint "
                "where conrelid = 'research.alpha_health'::regclass and contype in ('u','c')")
    assert "alpha_health_outcome_check" in cons and "alpha_health_run_id_key" in cons
