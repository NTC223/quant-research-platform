from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.db.health import upsert_health
from app.services.resource_meter import Usage


async def _make_run(conn, alpha_id: int = 99401) -> int:
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES (99400, 'health_test_user', 'health_test@example.com', 'kc_health')
        ON CONFLICT (id) DO NOTHING
        """
    )
    await conn.execute(
        """
        INSERT INTO research.alpha (id, user_id, name, expression, settings)
        VALUES ($1, 99400, 'health_test_alpha', 'rank(close)', '{}')
        ON CONFLICT (id) DO NOTHING
        """,
        alpha_id,
    )
    return await conn.fetchval(
        """
        INSERT INTO research.alpha_runs (
            alpha_id, anchor_date, trigger_type, status, portfolio_rule_version, data_build_id
        ) VALUES ($1, $2, 'manual', 'success', '1', 'BUILD_TEST')
        RETURNING id
        """,
        alpha_id,
        dt.date(2024, 1, 2),
    )


@pytest.mark.asyncio
async def test_upsert_writes_all_columns(conn):
    run_id = await _make_run(conn)
    await upsert_health(conn, run_id, Usage(3.0, 2.0, 512.0), "success", "pod-a")
    row = await conn.fetchrow("select * from research.alpha_health where run_id=$1", run_id)
    assert (
        row["cpu_seconds"], row["wall_seconds"], row["cpu_usage_pct"],
        row["ram_usage_mb"], row["worker_id"], row["outcome"],
    ) == (
        Decimal("3.00"), Decimal("2.00"), Decimal("150.00"),
        Decimal("512.00"), "pod-a", "success",
    )


@pytest.mark.asyncio
async def test_upsert_twice_keeps_one_row(conn):
    run_id = await _make_run(conn)
    await upsert_health(conn, run_id, Usage(1.0, 1.0, 1.0), "failed", "a")
    await upsert_health(conn, run_id, Usage(2.0, 2.0, 2.0), "success", "b")
    assert await conn.fetchval(
        "select count(*) from research.alpha_health where run_id=$1", run_id
    ) == 1
    row = await conn.fetchrow("select * from research.alpha_health where run_id=$1", run_id)
    assert row["outcome"] == "success"
    assert row["worker_id"] == "b"
    assert row["cpu_seconds"] == Decimal("2.00")


@pytest.mark.asyncio
async def test_upsert_all_none_usage(conn):
    run_id = await _make_run(conn)
    await upsert_health(conn, run_id, Usage.EMPTY, "success", "a")
    row = await conn.fetchrow("select * from research.alpha_health where run_id=$1", run_id)
    assert row["cpu_seconds"] is None
    assert row["wall_seconds"] is None
    assert row["cpu_usage_pct"] is None
    assert row["ram_usage_mb"] is None
    assert row["outcome"] == "success"
