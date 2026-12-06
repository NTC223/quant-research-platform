import asyncpg
import pytest

from app.db import users as users_repo

PROFILE_COLS = {
    "user_id", "first_name", "last_name", "legal_name", "phone", "sms_consent", "gender",
    "photo_url", "show_photo", "show_name", "country", "city", "university", "degree",
    "graduation_year", "major", "gpa", "max_gpa", "is_stem", "is_employed",
    "created_at", "updated_at",
}


async def _user(conn, name):
    return await users_repo.create_user(conn, email=f"{name}@example.com", username=name)


@pytest.mark.asyncio
async def test_table_has_expected_columns(conn):
    rows = await conn.fetch(
        "select column_name from information_schema.columns "
        "where table_schema = 'auth' and table_name = 'user_profiles'"
    )
    assert {r["column_name"] for r in rows} == PROFILE_COLS


@pytest.mark.asyncio
async def test_defaults_and_one_row_per_user(conn):
    u = await _user(conn, "prof_defaults")
    await conn.execute("insert into user_profiles (user_id) values ($1)", u.id)
    r = await conn.fetchrow("select * from user_profiles where user_id = $1", u.id)
    assert r["sms_consent"] is False and r["show_photo"] is False and r["show_name"] is False
    assert r["first_name"] is None and r["gpa"] is None
    with pytest.raises(asyncpg.UniqueViolationError):
        await conn.execute("insert into user_profiles (user_id) values ($1)", u.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("idx,col,value", [
    (0, "gender", "robot"),
    (1, "graduation_year", 1900),
    (2, "graduation_year", 2200),
    (3, "gpa", -1),
    (4, "max_gpa", 0),
])
async def test_check_constraints_reject_bad_values(conn, idx, col, value):
    u = await _user(conn, f"prof_bad_{idx}")
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(f"insert into user_profiles (user_id, {col}) values ($1, $2)", u.id, value)


@pytest.mark.asyncio
async def test_gpa_cannot_exceed_max_gpa(conn):
    u = await _user(conn, "prof_gpa")
    with pytest.raises(asyncpg.CheckViolationError):
        async with conn.transaction():
            await conn.execute(
                "insert into user_profiles (user_id, gpa, max_gpa) values ($1, 4.5, 4.0)", u.id
            )
    await conn.execute(
        "insert into user_profiles (user_id, gpa, max_gpa) values ($1, 3.5, 4.0)", u.id
    )


@pytest.mark.asyncio
async def test_deleting_user_cascades_to_profile(conn):
    u = await _user(conn, "prof_cascade")
    await conn.execute("insert into user_profiles (user_id) values ($1)", u.id)
    await conn.execute("delete from users where id = $1", u.id)
    assert await conn.fetchval("select count(*) from user_profiles where user_id = $1", u.id) == 0
