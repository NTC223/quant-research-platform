import datetime as dt

import pytest

pytestmark = pytest.mark.asyncio

D1 = dt.date(2026, 3, 19)
D2 = dt.date(2026, 3, 20)


async def _seed_ranking(conn, vid, day, position, score, status="ranked"):
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        day,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_ranking (alpha_id, session_d, rank_score, rank_status)"
        " VALUES ($1, $2, $3, $4)"
        " ON CONFLICT (alpha_id, session_d) DO UPDATE SET rank_score=EXCLUDED.rank_score, rank_status=EXCLUDED.rank_status",
        vid, day, score, status,
    )


async def test_leaderboard_defaults_to_latest_day_and_sorts_by_position(
    authed_client, conn, seeded_ranked_alpha
):
    _, vid = seeded_ranked_alpha
    await _seed_ranking(conn, vid, D1, 5, 0.1)
    await _seed_ranking(conn, vid, D2, 1, 0.9)

    r = await authed_client.get("/api/v1/leaderboard")
    assert r.status_code == 200
    body = r.json()
    assert body["items"][0]["rank_position"] == 1
    assert body["items"][0]["datetime"].startswith("2026-03-20")


async def test_leaderboard_filters_by_rank_status(authed_client, conn, seeded_ranked_alpha):
    _, vid = seeded_ranked_alpha
    await _seed_ranking(conn, vid, D2, None, None, status="undefined")
    r = await authed_client.get("/api/v1/leaderboard", params={"rank_status": "ranked"})
    assert r.status_code == 200
    assert all(i["rank_status"] == "ranked" for i in r.json()["items"])


async def test_leaderboard_paginates(authed_client, conn, seeded_ranked_alpha):
    _, vid = seeded_ranked_alpha
    await _seed_ranking(conn, vid, D2, 1, 0.9)
    r = await authed_client.get("/api/v1/leaderboard", params={"limit": 1, "offset": 0})
    assert r.status_code == 200
    assert len(r.json()["items"]) <= 1


async def test_unranked_rows_sort_last_deterministically(
    authed_client, conn, seeded_ranked_alpha
):
    _, vid = seeded_ranked_alpha
    _, vid2 = await _seed_alpha(conn, "rank-alpha-unranked-2")
    await _seed_ranking(conn, vid, D2, 1, 0.9, status="ranked")
    await _seed_ranking(conn, vid2, D2, None, None, status="new")
    r = await authed_client.get("/api/v1/leaderboard")
    positions = [i["rank_position"] for i in r.json()["items"]]
    assert positions == sorted(positions, key=lambda p: (p is None, p))


async def test_rank_history_returns_series_for_an_alpha(
    authed_client, conn, seeded_ranked_alpha
):
    alpha_id, vid = seeded_ranked_alpha
    for i in range(4):
        _, a_id = await _seed_alpha(conn, f"higher-{i}")
        await _seed_ranking(conn, a_id, D1, None, 0.9 - i * 0.1)
    await _seed_ranking(conn, vid, D1, 5, 0.1)
    await _seed_ranking(conn, vid, D2, 1, 0.9)

    r = await authed_client.get(f"/api/v1/alphas/{alpha_id}/rank-history")
    assert r.status_code == 200
    items = r.json()["items"]
    assert [i["rank_position"] for i in items] == [5, 1]


async def test_rank_history_respects_date_range(
    authed_client, conn, seeded_ranked_alpha
):
    alpha_id, vid = seeded_ranked_alpha
    await _seed_ranking(conn, vid, D1, 5, 0.1)
    await _seed_ranking(conn, vid, D2, 1, 0.9)

    r = await authed_client.get(
        f"/api/v1/alphas/{alpha_id}/rank-history",
        params={"date_from": D2.isoformat()},
    )
    assert [i["rank_position"] for i in r.json()["items"]] == [1]


async def _seed_alpha(conn, name: str) -> tuple[int, int]:
    from app.db import alpha as alpha_repo
    from app.db import users as users_repo

    u = await users_repo.create_user(
        conn, email=f"{name}@e.com", username=name
    )
    a, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=u.id, name=name, description=None, tags=[],
        expression="close", settings={},
    )
    await conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on) VALUES ($1, CURRENT_DATE, now(), NULL) ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL",
        a.id,
    )
    return a.id, a.id


async def test_leaderboard_total_la_tong_that_khong_phai_so_dong_trang_hien_tai(
    authed_client, conn, seeded_ranked_alpha
):
    _, vid1 = seeded_ranked_alpha
    _, vid2 = await _seed_alpha(conn, "rank-alpha-2")
    _, vid3 = await _seed_alpha(conn, "rank-alpha-3")

    await _seed_ranking(conn, vid1, D2, 1, 0.9)
    await _seed_ranking(conn, vid2, D2, 2, 0.8)
    await _seed_ranking(conn, vid3, D2, 3, 0.7)

    resp = await authed_client.get("/api/v1/leaderboard", params={"limit": 1, "offset": 0})

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 1
    assert body["total"] == 3


async def test_rank_history_total_la_tong_that(
    authed_client, conn, seeded_ranked_alpha
):
    alpha_id, vid = seeded_ranked_alpha
    for day_offset in range(5):
        day = D1 + dt.timedelta(days=day_offset)
        await _seed_ranking(conn, vid, day, day_offset + 1, 0.5)

    resp = await authed_client.get(
        f"/api/v1/alphas/{alpha_id}/rank-history", params={"limit": 2, "offset": 0}
    )

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 2
    assert body["total"] == 5


async def test_rank_from_score(authed_client, conn, seeded_ranked_alpha):
    _, vid1 = seeded_ranked_alpha
    _, vid2 = await _seed_alpha(conn, "rank-score-2")
    _, vid3 = await _seed_alpha(conn, "rank-score-3")

    day = dt.date(2026, 4, 1)
    await _seed_ranking(conn, vid1, day, None, 0.5, status="ranked")
    await _seed_ranking(conn, vid2, day, None, None, status="new")
    await _seed_ranking(conn, vid3, day, None, 0.9, status="ranked")

    resp = await authed_client.get("/api/v1/leaderboard", params={"date": day.isoformat()})
    assert resp.status_code == 200
    items = resp.json()["items"]
    ranks_by_id = {i["alpha_id"]: (i["rank_score"], i["rank_position"]) for i in items}
    assert ranks_by_id[vid1][1] == 2
    assert ranks_by_id[vid2][1] is None
    assert ranks_by_id[vid3][1] == 1


async def test_tie_broken_by_alpha_id(authed_client, conn):
    _, va = await _seed_alpha(conn, "rank-tie-a")
    _, vb = await _seed_alpha(conn, "rank-tie-b")
    lo, hi = min(va, vb), max(va, vb)
    day = dt.date(2026, 4, 2)
    await _seed_ranking(conn, hi, day, None, 0.7)
    await _seed_ranking(conn, lo, day, None, 0.7)

    resp = await authed_client.get("/api/v1/leaderboard", params={"date": day.isoformat()})
    assert resp.status_code == 200
    pos = {i["alpha_id"]: i["rank_position"] for i in resp.json()["items"]}
    assert pos[lo] == 1
    assert pos[hi] == 2


async def test_api_drawdown_matches_pool():
    from app.db.ranking import _drawdown
    pnl = [-1_000_000.0, -1_000_000.0, 3_000_000.0, -1_000_000.0]
    book = 20_000_000.0
    assert _drawdown(pnl, book) == pytest.approx(-0.1)

