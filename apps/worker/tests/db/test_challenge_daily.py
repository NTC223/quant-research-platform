from __future__ import annotations

import datetime as dt
import uuid
import pytest

from app.challenge.daily_points import daily_points, quality, run


def test_quality_universe_factor():
    q = quality(fitness=1.0, self_corr_max=0.0, universe_size=200, ref_size=3000)
    assert round(q, 3) == 3.873


def test_self_corr_null_and_ge_one():
    q_null = quality(fitness=1.5, self_corr_max=None, universe_size=3000, ref_size=3000)
    assert q_null == 1.5

    q_one = quality(fitness=1.5, self_corr_max=1.0, universe_size=3000, ref_size=3000)
    assert q_one == 0.0

    q_greater = quality(fitness=1.5, self_corr_max=1.2, universe_size=3000, ref_size=3000)
    assert q_greater == 0.0

    q_neg = quality(fitness=-0.5, self_corr_max=0.0, universe_size=3000, ref_size=3000)
    assert q_neg == 0.0


def test_single_user_gets_2000_pure():
    pts = daily_points({101: [2.5]})
    assert pts == {101: 2000.0}

    pts_multi = daily_points({101: [1.2, 1.8, 2.0]})
    assert pts_multi == {101: 2000.0}


def test_ratio_to_best_pure():
    pts = daily_points({1: [2.0], 2: [1.0, 1.0]})
    assert pts == pytest.approx({1: 1000.0, 2: 1000.0})


async def _seed_user_and_alpha_version(
    conn,
    *,
    user_id: int,
    username: str,
    alpha_name: str,
    universe: str = "TOP1000",
    fitness: float = 1.10,
    self_corr_max: float | None = None,
    submitted_at: dt.datetime,
) -> int:
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES ($1, $2, $2 || '@test.io', 'kc_' || $2)
        ON CONFLICT (id) DO NOTHING
        """,
        user_id,
        username,
    )
    aid = await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, settings) VALUES ($1, $2, 'rank(close) + ' || $2, jsonb_build_object('universe', $3::text, 'delay', 1)) RETURNING id",
        user_id,
        alpha_name,
        universe,
    )
    rid = await conn.fetchval(
        "INSERT INTO alpha_runs (alpha_id, trigger_type, status) "
        "VALUES ($1, 'manual', 'success') RETURNING id",
        aid,
    )
    await conn.execute(
        "INSERT INTO research.run_result (run_id, fitness) VALUES ($1, $2)",
        rid,
        fitness,
    )
    if self_corr_max is not None:
        await conn.execute(
            "INSERT INTO research.self_correlation_check (run_id, request_id, checked_at, max_corr, passed) "
            "VALUES ($1, gen_random_uuid(), now(), $2, true)",
            rid,
            self_corr_max,
        )
    job_id = uuid.uuid4()
    await conn.execute(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, updated_at
        ) VALUES ($1, $2, $3, $4, 'is', $2)
        """,
        aid,
        submitted_at,
        job_id,
        rid,
    )
    return aid


@pytest.mark.asyncio
async def test_single_user_gets_2000(conn):
    et_date = dt.date(2026, 10, 20)
    sub_dt = dt.datetime(2026, 10, 20, 15, 0, tzinfo=dt.timezone.utc)
    uid = 99001
    await _seed_user_and_alpha_version(
        conn,
        user_id=uid,
        username="single_user_2000",
        alpha_name="alpha_single",
        universe="TOP1000",
        fitness=1.5,
        submitted_at=sub_dt,
    )

    await run(et_date, conn=conn)

    row = await conn.fetchrow(
        "SELECT * FROM challenge_points WHERE user_id = $1 AND et_date = $2 AND formula_version = 'p3-v2'",
        uid,
        et_date,
    )
    assert row is not None
    assert row["points_raw"] == 2000.0
    assert row["formula_version"] == "p3-v2"


@pytest.mark.asyncio
async def test_ratio_to_best(conn):
    et_date = dt.date(2026, 10, 21)
    sub_dt = dt.datetime(2026, 10, 21, 14, 0, tzinfo=dt.timezone.utc)
    u1, u2 = 99002, 99003

    await _seed_user_and_alpha_version(
        conn,
        user_id=u1,
        username="ratio_user_1",
        alpha_name="a_u1",
        universe="TOP3000",
        fitness=2.0,
        self_corr_max=0.0,
        submitted_at=sub_dt,
    )

    await _seed_user_and_alpha_version(
        conn,
        user_id=u2,
        username="ratio_user_2",
        alpha_name="a_u2_1",
        universe="TOP3000",
        fitness=1.0,
        self_corr_max=0.0,
        submitted_at=sub_dt,
    )
    await _seed_user_and_alpha_version(
        conn,
        user_id=u2,
        username="ratio_user_2",
        alpha_name="a_u2_2",
        universe="TOP3000",
        fitness=1.0,
        self_corr_max=0.0,
        submitted_at=sub_dt,
    )

    await run(et_date, conn=conn)

    r1 = await conn.fetchrow(
        "SELECT * FROM challenge_points WHERE user_id = $1 AND et_date = $2 AND formula_version = 'p3-v2'",
        u1,
        et_date,
    )
    r2 = await conn.fetchrow(
        "SELECT * FROM challenge_points WHERE user_id = $1 AND et_date = $2 AND formula_version = 'p3-v2'",
        u2,
        et_date,
    )
    assert r1 is not None and r2 is not None
    assert round(r1["points_raw"]) == 1000
    assert round(r2["points_raw"]) == 1000


@pytest.mark.asyncio
async def test_rerun_does_not_double(conn):
    et_date = dt.date(2026, 10, 22)
    sub_dt = dt.datetime(2026, 10, 22, 12, 0, tzinfo=dt.timezone.utc)
    uid = 99004
    await _seed_user_and_alpha_version(
        conn,
        user_id=uid,
        username="rerun_user",
        alpha_name="alpha_rerun",
        universe="TOP1000",
        fitness=1.2,
        submitted_at=sub_dt,
    )

    await run(et_date, conn=conn)
    await run(et_date, conn=conn)

    count = await conn.fetchval(
        "SELECT count(*) FROM challenge_points WHERE user_id = $1 AND et_date = $2",
        uid,
        et_date,
    )
    assert count == 1


def test_config_missing_keys_raises_key_error(tmp_path):
    from app.challenge.daily_points import load_points_config
    bad_yaml = tmp_path / "bad_points.yaml"
    bad_yaml.write_text("formula_version: p3-v2\n", encoding="utf-8")
    with pytest.raises(KeyError) as exc:
        load_points_config(bad_yaml)
    assert "daily_cap" in str(exc.value)


@pytest.mark.asyncio
async def test_et_date_boundary(conn):
    from zoneinfo import ZoneInfo
    et_tz = ZoneInfo("America/New_York")

    uid_summer = 99005
    uid_winter = 99006

    summer_d1 = dt.date(2026, 7, 15)
    summer_d2 = dt.date(2026, 7, 16)
    sub_summer_1 = dt.datetime(2026, 7, 15, 23, 30, tzinfo=et_tz)
    sub_summer_2 = dt.datetime(2026, 7, 16, 0, 30, tzinfo=et_tz)

    await _seed_user_and_alpha_version(
        conn,
        user_id=uid_summer,
        username="u_summer",
        alpha_name="a_summer_1",
        universe="TOP1000",
        fitness=1.2,
        submitted_at=sub_summer_1,
    )
    await _seed_user_and_alpha_version(
        conn,
        user_id=uid_summer,
        username="u_summer",
        alpha_name="a_summer_2",
        universe="TOP1000",
        fitness=1.4,
        submitted_at=sub_summer_2,
    )

    await run(summer_d1, conn=conn)
    r_summer_1 = await conn.fetchrow(
        "SELECT * FROM challenge_points WHERE user_id = $1 AND et_date = $2 AND formula_version = 'p3-v2'",
        uid_summer,
        summer_d1,
    )
    assert r_summer_1 is not None

    await run(summer_d2, conn=conn)
    r_summer_2 = await conn.fetchrow(
        "SELECT * FROM challenge_points WHERE user_id = $1 AND et_date = $2 AND formula_version = 'p3-v2'",
        uid_summer,
        summer_d2,
    )
    assert r_summer_2 is not None

    winter_d1 = dt.date(2026, 12, 15)
    winter_d2 = dt.date(2026, 12, 16)
    sub_winter_1 = dt.datetime(2026, 12, 15, 23, 30, tzinfo=et_tz)
    sub_winter_2 = dt.datetime(2026, 12, 16, 0, 30, tzinfo=et_tz)

    await _seed_user_and_alpha_version(
        conn,
        user_id=uid_winter,
        username="u_winter",
        alpha_name="a_winter_1",
        universe="TOP1000",
        fitness=1.1,
        submitted_at=sub_winter_1,
    )
    await _seed_user_and_alpha_version(
        conn,
        user_id=uid_winter,
        username="u_winter",
        alpha_name="a_winter_2",
        universe="TOP1000",
        fitness=1.3,
        submitted_at=sub_winter_2,
    )

    await run(winter_d1, conn=conn)
    r_winter_1 = await conn.fetchrow(
        "SELECT * FROM challenge_points WHERE user_id = $1 AND et_date = $2 AND formula_version = 'p3-v2'",
        uid_winter,
        winter_d1,
    )
    assert r_winter_1 is not None

    await run(winter_d2, conn=conn)
    r_winter_2 = await conn.fetchrow(
        "SELECT * FROM challenge_points WHERE user_id = $1 AND et_date = $2 AND formula_version = 'p3-v2'",
        uid_winter,
        winter_d2,
    )
    assert r_winter_2 is not None
