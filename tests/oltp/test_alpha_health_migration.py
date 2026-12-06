import pathlib

import asyncpg
import pytest

MIGRATION = pathlib.Path("infra/postgres/migrations/2026-11-11-v2-11-alpha-health.sql")


async def _make_old_schema(conn):
    await conn.execute("CREATE SCHEMA ah_mig_test")
    await conn.execute("CREATE TABLE ah_mig_test.alpha_runs (id BIGSERIAL PRIMARY KEY)")
    await conn.execute("""
        CREATE TABLE ah_mig_test.alpha_health (
            id            BIGSERIAL PRIMARY KEY,
            run_id        BIGINT NOT NULL REFERENCES ah_mig_test.alpha_runs(id) ON DELETE CASCADE,
            cpu_usage_pct NUMERIC(7,2),
            ram_usage_mb  NUMERIC(10,2),
            recorded_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")


@pytest.mark.asyncio
async def test_migration_dedups_before_unique(conn):
    await _make_old_schema(conn)
    run_id = await conn.fetchval("INSERT INTO ah_mig_test.alpha_runs DEFAULT VALUES RETURNING id")
    await conn.execute(
        "INSERT INTO ah_mig_test.alpha_health (run_id, cpu_usage_pct, recorded_at) "
        "VALUES ($1, 1, now() - interval '2 hours'), ($1, 2, now() - interval '1 hour')", run_id)
    sql = MIGRATION.read_text().replace("research.alpha_health", "ah_mig_test.alpha_health")
    sql = sql.replace("\nBEGIN;\n", "\n").replace("\nCOMMIT;\n", "\n")
    await conn.execute(sql)
    rows = await conn.fetch("SELECT cpu_usage_pct FROM ah_mig_test.alpha_health WHERE run_id=$1", run_id)
    assert len(rows) == 1 and rows[0]["cpu_usage_pct"] == 2


async def _new_run(conn):
    return await conn.fetchval("SELECT id FROM research.alpha_runs LIMIT 1")


@pytest.mark.asyncio
async def test_outcome_check_rejects_unknown(conn, seeded_alpha):
    run_id = await _new_run(conn)
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO research.alpha_health (run_id, outcome) VALUES ($1, 'weird')", run_id)


@pytest.mark.asyncio
async def test_upsert_on_run_id_conflict(conn, seeded_alpha):
    run_id = await _new_run(conn)
    for cpu in (1, 2):
        await conn.execute(
            "INSERT INTO research.alpha_health (run_id, cpu_seconds, outcome) VALUES ($1, $2, 'success') "
            "ON CONFLICT (run_id) DO UPDATE SET cpu_seconds = EXCLUDED.cpu_seconds", run_id, cpu)
    assert await conn.fetchval("SELECT count(*) FROM research.alpha_health WHERE run_id=$1", run_id) == 1
