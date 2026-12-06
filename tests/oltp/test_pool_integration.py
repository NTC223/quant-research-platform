import pytest


@pytest.mark.asyncio
async def test_search_path_points_at_research(conn):
    got = await conn.fetchval("show search_path")
    assert "research" in got


@pytest.mark.asyncio
async def test_insert_without_schema_lands_in_research(conn):
    await conn.execute(
        "insert into users (username, email, keycloak_id) "
        "values ($1, $2, $3)",
        "probe", "probe@example.com", "x",
    )
    got = await conn.fetchval(
        "select count(*) from auth.users where username = $1", "probe"
    )
    assert got == 1


@pytest.mark.asyncio
async def test_jsonb_roundtrips_as_object_not_string(conn):
    got = await conn.fetchval("select $1::jsonb", {"a": [1, 2]})
    assert got == {"a": [1, 2]}, "thiếu type codec -> JSONB trả về str"
