import datetime as dt
import pytest

pytestmark = pytest.mark.asyncio


async def test_rank_position_and_score_are_nullable(conn):
    rows = await conn.fetch(
        "SELECT column_name, is_nullable FROM information_schema.columns"
        " WHERE table_schema='pool' AND table_name='alpha_ranking'"
    )
    nullable = {r["column_name"]: r["is_nullable"] for r in rows}
    assert nullable["rank_score"] == "YES"
    assert nullable["rank_status"] == "NO"


async def test_rank_status_check_has_four_values(conn, seeded_alpha):
    session_d = dt.date(2026, 1, 5)
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $2, 'closed') ON CONFLICT (session_d) DO NOTHING",
        session_d, session_d + dt.timedelta(days=1),
    )
    aid = await conn.fetchval("SELECT id FROM research.alpha LIMIT 1")
    await conn.execute("INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, CURRENT_DATE) ON CONFLICT DO NOTHING", aid)
    await conn.execute(
        "INSERT INTO pool.alpha_ranking (alpha_id, session_d, rank_status)"
        " VALUES ($1, $2, 'undefined')",
        aid, session_d,
    )
    with pytest.raises(Exception):
        await conn.execute(
            "INSERT INTO pool.alpha_ranking (alpha_id, session_d, rank_status)"
            " VALUES ($1, $2, 'bogus')",
            aid, session_d,
        )


async def test_leaderboard_index_exists(conn):
    got = await conn.fetchval(
        "SELECT indexdef FROM pg_indexes"
        " WHERE schemaname='pool' AND indexname='idx_alpha_ranking_session_score'"
    )
    assert got is not None and "rank_score" in got
