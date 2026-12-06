from datetime import date

import pytest

from app.db import runs as repo
from app.db import alpha as alpha_repo
from app.db import users as users_repo


async def _user_alpha_version(conn, name):
    u = await users_repo.create_user(
        conn, email=f"{name}@e.com", username=name
    )
    a, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=u.id, name=name, description=None, tags=[],
        expression="close", settings={},
    )
    return u, a, a


async def _version(conn, name):
    _, _, v = await _user_alpha_version(conn, name)
    return v


@pytest.mark.asyncio
async def test_create_run_defaults_to_queued(conn):
    v = await _version(conn, "r1")
    run = await repo.create_run(
        conn, alpha_id=v.id, universe="SP500",
        backtest_start_date=date(2020, 1, 1), backtest_end_date=date(2020, 12, 31), settings={},
    )
    assert run.status == "queued"


@pytest.mark.asyncio
async def test_status_transitions_are_persisted(conn):
    v = await _version(conn, "r2")
    run = await repo.create_run(
        conn, alpha_id=v.id, universe="SP500",
        backtest_start_date=date(2020, 1, 1), backtest_end_date=date(2020, 12, 31), settings={},
    )
    assert (await repo.set_status(conn, run.id, "running")).started_at is not None
    done = await repo.set_status(conn, run.id, "failed", error_msg="boom")
    assert done.status == "failed" and done.error_msg == "boom"
    assert done.ended_at is not None


@pytest.mark.asyncio
async def test_run_carries_alpha_id_and_user_id(conn):
    u, a, v = await _user_alpha_version(conn, "r4")
    run = await repo.create_run(
        conn, alpha_id=v.id, universe="SP500",
        backtest_start_date=date(2020, 1, 1), backtest_end_date=date(2020, 12, 31), settings={},
    )
    assert run.alpha_id == a.id
    assert run.user_id == u.id

    fetched = await repo.get_run(conn, run.id)
    assert fetched.alpha_id == a.id and fetched.user_id == u.id


@pytest.mark.asyncio
async def test_count_runs_matches_list_runs_filters(conn):
    u, a, va = await _user_alpha_version(conn, "r5")
    v2 = await _version(conn, "r6")
    await repo.create_run(
        conn, alpha_id=va.id, universe="SP500",
        backtest_start_date=date(2020, 1, 1), backtest_end_date=date(2020, 12, 31), settings={},
    )
    await repo.create_run(
        conn, alpha_id=v2.id, universe="SP500",
        backtest_start_date=date(2020, 1, 1), backtest_end_date=date(2020, 12, 31), settings={},
    )
    assert await repo.count_runs(conn, user_id=u.id) == 1
    assert await repo.count_runs(conn, alpha_id=a.id) == 1
    total_now = await repo.count_runs(conn)
    items = await repo.list_runs(conn, limit=1)
    assert total_now >= 2
    assert len(items) == 1, "list_runs vẫn phải tôn trọng limit dù count không bị cắt"


@pytest.mark.asyncio
async def test_job_id_is_unique(conn):
    import uuid
    v = await _version(conn, "r3")
    job = uuid.uuid4()
    await repo.create_run(conn, alpha_id=v.id, trigger_type="os_validation", job_id=job, universe="SP500", backtest_start_date=date(2020, 1, 1), backtest_end_date=date(2020, 12, 31), settings={})
    with pytest.raises(Exception):
        await repo.create_run(conn, alpha_id=v.id, trigger_type="os_validation", job_id=job, universe="SP500", backtest_start_date=date(2020, 1, 1), backtest_end_date=date(2020, 12, 31), settings={})
