import datetime as dt

import pytest

from app.db import alpha as alpha_repo
from app.db import profile as repo
from app.db import runs as runs_repo
from app.db import users as users_repo


async def _user(conn, name):
    return await users_repo.create_user(conn, email=f"{name}@example.com", username=name)


async def _version(conn, user_id, name="a"):
    a, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=user_id, name=name, description=None, tags=[],
        expression=f"close_{name}", settings={},
    )
    return a.id


async def _run(conn, alpha_id, when, trigger="manual"):
    r = await runs_repo.create_run(
        conn, alpha_id=alpha_id, universe="STUB5",
        backtest_start_date=dt.date(2020, 1, 1), backtest_end_date=dt.date(2020, 12, 31),
        settings={}, trigger_type=trigger,
    )
    await conn.execute("update alpha_runs set created_at = $2 where id = $1", r.id, when)
    return r.id


async def _mark_submitted(conn, alpha_id, when):
    run_id = await _run(conn, alpha_id, when)
    await conn.execute(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, updated_at
        ) VALUES ($1, $2, gen_random_uuid(), $3, 'is', $2)
        """,
        alpha_id, when, run_id,
    )


def _utc(y, m, d, h=12):
    return dt.datetime(y, m, d, h, tzinfo=dt.timezone.utc)


BASIC = dict(
    first_name="Minh", last_name="Anh", legal_name="Pham Thi Minh Anh", phone="+84942364996",
    sms_consent=True, gender="female", photo_url="/api/v1/community/uploads/a.png",
    show_photo=True, show_name=False,
)


@pytest.mark.asyncio
async def test_get_profile_without_row_returns_defaults_and_writes_nothing(conn):
    u = await _user(conn, "p_empty")
    p = await repo.get_profile(conn, u.id)
    assert p.user_id == u.id and p.first_name is None and p.show_photo is False
    assert await conn.fetchval("select count(*) from user_profiles where user_id = $1", u.id) == 0


@pytest.mark.asyncio
async def test_save_basic_then_get_roundtrip_and_replaces_section(conn):
    u = await _user(conn, "p_basic")
    saved = await repo.save_basic(conn, u.id, **BASIC)
    assert saved.first_name == "Minh" and saved.sms_consent is True and saved.show_photo is True
    again = await repo.save_basic(conn, u.id, **{**BASIC, "first_name": None, "phone": None})
    assert again.first_name is None and again.phone is None and again.last_name == "Anh"
    assert (await repo.get_profile(conn, u.id)).last_name == "Anh"


@pytest.mark.asyncio
async def test_each_section_only_touches_its_own_columns(conn):
    u = await _user(conn, "p_sections")
    await repo.save_basic(conn, u.id, **BASIC)
    await repo.save_location(conn, u.id, country="Vietnam", city="Hanoi")
    await repo.save_education(
        conn, u.id, university="PTIT", degree="Bachelor's Degree", graduation_year=2027,
        major="IT", gpa=3.5, max_gpa=4.0, is_stem=True,
    )
    p = await repo.save_employment(conn, u.id, is_employed=False)
    assert (p.first_name, p.country, p.city) == ("Minh", "Vietnam", "Hanoi")
    assert (p.university, p.graduation_year, p.gpa, p.max_gpa, p.is_stem) == ("PTIT", 2027, 3.5, 4.0, True)
    assert p.is_employed is False
    p2 = await repo.save_location(conn, u.id, country="Japan", city=None)
    assert p2.country == "Japan" and p2.city is None and p2.university == "PTIT"


@pytest.mark.asyncio
async def test_profiles_are_per_user(conn):
    a, b = await _user(conn, "p_a"), await _user(conn, "p_b")
    await repo.save_location(conn, a.id, country="Vietnam", city="Hanoi")
    assert (await repo.get_profile(conn, b.id)).country is None


@pytest.mark.asyncio
async def test_public_photo_url_only_when_show_photo(conn):
    u = await _user(conn, "p_photo")
    assert await repo.public_photo_url(conn, u.id) is None
    await repo.save_basic(conn, u.id, **{**BASIC, "show_photo": False})
    assert await repo.public_photo_url(conn, u.id) is None
    await repo.save_basic(conn, u.id, **{**BASIC, "show_photo": True})
    assert await repo.public_photo_url(conn, u.id) == "/api/v1/community/uploads/a.png"


@pytest.mark.asyncio
async def test_simulated_by_day_counts_only_own_manual_runs(conn):
    me, other = await _user(conn, "p_sim_me"), await _user(conn, "p_sim_other")
    mv, ov = await _version(conn, me.id), await _version(conn, other.id)
    await _run(conn, mv, _utc(2026, 10, 1))
    await _run(conn, mv, _utc(2026, 10, 1, 18))
    await _run(conn, mv, _utc(2026, 10, 3))
    await _run(conn, mv, _utc(2026, 10, 1), trigger="os_validation")
    await _run(conn, mv, _utc(2026, 10, 1), trigger="schedule")
    await _run(conn, ov, _utc(2026, 10, 1))
    got = await repo.simulated_by_day(conn, me.id, "UTC")
    assert got == {dt.date(2026, 10, 1): 2, dt.date(2026, 10, 3): 1}


@pytest.mark.asyncio
async def test_simulated_by_day_respects_timezone(conn):
    me = await _user(conn, "p_sim_tz")
    v = await _version(conn, me.id)
    await _run(conn, v, _utc(2026, 10, 1, 20))
    assert await repo.simulated_by_day(conn, me.id, "UTC") == {dt.date(2026, 10, 1): 1}
    assert await repo.simulated_by_day(conn, me.id, "Asia/Ho_Chi_Minh") == {dt.date(2026, 10, 2): 1}


@pytest.mark.asyncio
async def test_submitted_by_day_uses_submitted_at_not_alpha_status(conn):
    me, other = await _user(conn, "p_sub_me"), await _user(conn, "p_sub_other")
    v1, v2 = await _version(conn, me.id, "s1"), await _version(conn, me.id, "s2")
    ov = await _version(conn, other.id, "s3")
    await _version(conn, me.id, "never_submitted")
    await _mark_submitted(conn, v1, _utc(2026, 9, 28))
    await _mark_submitted(conn, v2, _utc(2026, 9, 28, 1))
    await _mark_submitted(conn, ov, _utc(2026, 9, 28))
    assert await repo.submitted_by_day(conn, me.id, "UTC") == {dt.date(2026, 9, 28): 2}
