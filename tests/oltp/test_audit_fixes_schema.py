import datetime as dt
import pathlib
import re

import pytest

MIGRATION_PATH = pathlib.Path("infra/postgres/migrations/2026-11-18-audit-fixes.sql")
CONSTRAINTS_MIGRATION_PATH = pathlib.Path("infra/postgres/migrations/2026-11-19-audit-fixes-constraints.sql")


async def _constraint_defs(conn, schema: str, table: str, contype: str) -> dict[str, str]:
    rows = await conn.fetch(
        """
        SELECT con.conname, pg_get_constraintdef(con.oid) AS def
          FROM pg_constraint con
          JOIN pg_class c ON c.oid = con.conrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = $1 AND c.relname = $2 AND con.contype::text = $3
        """,
        schema,
        table,
        contype,
    )
    return {r["conname"]: re.sub(r"\b(pool|research|auth)\.", "", r["def"]) for r in rows}


@pytest.mark.asyncio
async def test_alpha_submission_os_deferred_since(conn):
    row = await conn.fetchrow(
        """
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = 'research'
          AND table_name = 'alpha_submission'
          AND column_name = 'os_deferred_since'
        """
    )
    assert row is not None, "research.alpha_submission thiếu cột os_deferred_since"
    assert row["data_type"] == "timestamp with time zone"
    assert row["is_nullable"] == "YES"


@pytest.mark.asyncio
async def test_stop_param_history_schema(conn):
    cols = await conn.fetch(
        """
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = 'pool'
          AND table_name = 'stop_param_history'
        """
    )
    col_map = {r["column_name"]: r for r in cols}
    assert col_map, "Bảng pool.stop_param_history không tồn tại"

    expected_cols = {
        "alpha_id": ("bigint", "NO"),
        "mu": ("double precision", "YES"),
        "sigma": ("double precision", "YES"),
        "tuw_alpha": ("double precision", "YES"),
        "beta": ("double precision", "YES"),
        "mu0": ("double precision", "YES"),
        "sigma0": ("double precision", "YES"),
        "delta": ("double precision", "YES"),
        "h": ("double precision", "YES"),
        "use_residual": ("boolean", "YES"),
        "frozen_at": ("timestamp with time zone", "NO"),
    }
    for col_name, (dtype, nullable) in expected_cols.items():
        assert col_name in col_map, f"pool.stop_param_history thiếu cột {col_name}"
        assert col_map[col_name]["data_type"] == dtype, f"{col_name} sai data_type"
        assert col_map[col_name]["is_nullable"] == nullable, f"{col_name} sai nullable"

    assert "superseded_at" not in col_map

    pk_cols = await conn.fetch(
        """
        SELECT kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.table_schema = kcu.table_schema
        WHERE tc.constraint_type = 'PRIMARY KEY'
          AND tc.table_schema = 'pool'
          AND tc.table_name = 'stop_param_history'
        ORDER BY kcu.ordinal_position
        """
    )
    pk_names = [r["column_name"] for r in pk_cols]
    assert pk_names == ["alpha_id", "frozen_at"], f"PK sai: {pk_names}"

    fks = await conn.fetch(
        """
        SELECT
            att2.attname AS column_name,
            cl.relname AS foreign_table_name,
            att.attname AS foreign_column_name,
            ns.nspname AS foreign_table_schema
        FROM pg_constraint con
        JOIN pg_class c ON c.oid = con.conrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute att2 ON att2.attrelid = c.oid AND att2.attnum = ANY(con.conkey)
        JOIN pg_class cl ON cl.oid = con.confrelid
        JOIN pg_namespace ns ON ns.oid = cl.relnamespace
        JOIN pg_attribute att ON att.attrelid = cl.oid AND att.attnum = ANY(con.confkey)
        WHERE con.contype = 'f'
          AND n.nspname = 'pool'
          AND c.relname = 'stop_param_history'
        """
    )
    fk_map = {(r["column_name"], r["foreign_table_schema"], r["foreign_table_name"], r["foreign_column_name"]) for r in fks}
    assert ("alpha_id", "pool", "member", "alpha_id") in fk_map, f"FK alpha_id sai: {fks}"


@pytest.mark.asyncio
async def test_mega_alpha_input_schema(conn):
    cols = await conn.fetch(
        """
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = 'pool'
          AND table_name = 'mega_alpha_input'
        """
    )
    col_map = {r["column_name"]: r for r in cols}
    assert col_map, "Bảng pool.mega_alpha_input không tồn tại"

    expected_cols = {
        "trade_date": ("date", "NO"),
        "alpha_id": ("bigint", "NO"),
        "os_run_id": ("bigint", "YES"),
    }
    for col_name, (dtype, nullable) in expected_cols.items():
        assert col_name in col_map, f"pool.mega_alpha_input thiếu cột {col_name}"
        assert col_map[col_name]["data_type"] == dtype, f"{col_name} sai data_type"
        assert col_map[col_name]["is_nullable"] == nullable, f"{col_name} sai nullable"

    pk_cols = await conn.fetch(
        """
        SELECT kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.table_schema = kcu.table_schema
        WHERE tc.constraint_type = 'PRIMARY KEY'
          AND tc.table_schema = 'pool'
          AND tc.table_name = 'mega_alpha_input'
        ORDER BY kcu.ordinal_position
        """
    )
    pk_names = [r["column_name"] for r in pk_cols]
    assert pk_names == ["trade_date", "alpha_id"], f"PK sai: {pk_names}"

    fks = set((await _constraint_defs(conn, "pool", "mega_alpha_input", "f")).values())
    assert "FOREIGN KEY (trade_date) REFERENCES mega_alpha_run(trade_date) ON DELETE CASCADE" in fks, fks
    assert "FOREIGN KEY (alpha_id) REFERENCES member(alpha_id)" in fks, fks
    assert "FOREIGN KEY (os_run_id, alpha_id) REFERENCES alpha_runs(id, alpha_id)" in fks, fks
    assert len(fks) == 3, f"thừa FK cũ: {fks}"


@pytest.mark.asyncio
async def test_mega_alpha_input_rejects_run_of_other_alpha(conn):
    import asyncpg

    await conn.execute(
        "INSERT INTO auth.users (id, username, email, keycloak_id) VALUES (97900, 'mai_fk', 'mai_fk@example.com', 'kc_mai_fk')"
    )
    for aid in (97901, 97902):
        await conn.execute(
            "INSERT INTO research.alpha (id, user_id, name, expression, settings) VALUES ($1, 97900, $2, $3, '{}')",
            aid, f"mai_fk_{aid}", f"rank(close) + {aid}",
        )
        await conn.execute("INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, CURRENT_DATE)", aid)
    run_other = await conn.fetchval(
        "INSERT INTO research.alpha_runs (alpha_id, trigger_type, status) VALUES (97902, 'os_validation', 'success') RETURNING id"
    )
    d = dt.date(2031, 1, 2)
    await conn.execute("INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed')", d)
    await conn.execute("INSERT INTO pool.mega_alpha_run (trade_date, method, filled_zero_days) VALUES ($1, 't', 0)", d)

    await conn.execute("INSERT INTO pool.mega_alpha_input (trade_date, alpha_id, os_run_id) VALUES ($1, 97901, NULL)", d)
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        async with conn.transaction():
            await conn.execute(
                "UPDATE pool.mega_alpha_input SET os_run_id = $2 WHERE trade_date = $1 AND alpha_id = 97901", d, run_other
            )


@pytest.mark.asyncio
async def test_alpha_submission_os_deferred_check(conn):
    checks = await _constraint_defs(conn, "research", "alpha_submission", "c")
    assert "alpha_submission_os_deferred_check" in checks, checks
    assert "os_deferred_since IS NULL" in checks["alpha_submission_os_deferred_check"]


@pytest.mark.asyncio
async def test_numeric_to_double_precision(conn):
    target_row = await conn.fetchrow(
        """
        SELECT data_type
        FROM information_schema.columns
        WHERE table_schema = 'pool'
          AND table_name = 'alpha_target'
          AND column_name = 'weight'
        """
    )
    assert target_row is not None
    assert target_row["data_type"] == "double precision"

    ranking_row = await conn.fetchrow(
        """
        SELECT data_type
        FROM information_schema.columns
        WHERE table_schema = 'pool'
          AND table_name = 'alpha_ranking'
          AND column_name = 'rank_score'
        """
    )
    assert ranking_row is not None
    assert ranking_row["data_type"] == "double precision"


@pytest.mark.asyncio
async def test_migration_file_idempotent(conn):
    assert MIGRATION_PATH.exists(), f"Không tìm thấy file {MIGRATION_PATH}"
    sql = MIGRATION_PATH.read_text()
    sql_clean = "\n".join(
        line for line in sql.splitlines()
        if line.strip().upper() not in ("BEGIN;", "COMMIT;", "BEGIN", "COMMIT")
    )
    await conn.execute(sql_clean)
    await conn.execute(sql_clean)


@pytest.mark.asyncio
async def test_constraints_migration_file_idempotent(conn):
    assert CONSTRAINTS_MIGRATION_PATH.exists(), f"Không tìm thấy file {CONSTRAINTS_MIGRATION_PATH}"
    sql = CONSTRAINTS_MIGRATION_PATH.read_text()
    sql_clean = "\n".join(
        line for line in sql.splitlines()
        if line.strip().upper() not in ("BEGIN;", "COMMIT;", "BEGIN", "COMMIT")
    )
    await conn.execute(sql_clean)
    await conn.execute(sql_clean)
    fks = await _constraint_defs(conn, "pool", "mega_alpha_input", "f")
    assert set(fks) == {"mega_alpha_input_trade_date_fkey", "mega_alpha_input_member_fkey", "mega_alpha_input_os_run_fkey"}, fks
    pk = await _constraint_defs(conn, "pool", "stop_param_history", "p")
    assert list(pk.values()) == ["PRIMARY KEY (alpha_id, frozen_at)"], pk
