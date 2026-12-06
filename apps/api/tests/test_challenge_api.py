from __future__ import annotations

import datetime as dt
import json

import pytest

pytestmark = pytest.mark.asyncio


async def _seed_user(conn, username: str, email: str | None = None) -> int:
    email = email or f"{username}@example.com"
    return await conn.fetchval(
        """
        insert into users (username, email, keycloak_id)
        values ($1, $2, $1)
        on conflict (username) do update set email = excluded.email
        returning id
        """,
        username,
        email,
    )


async def _seed_alpha_version(conn, user_id: int, alpha_name: str, version: str = "v1") -> tuple[int, int]:
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, settings) values ($1, $2, $3, '{}') returning id",
        user_id,
        alpha_name,
        f"close_{alpha_name}",
    )
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) values ($1, 'manual', 'success') returning id",
        aid,
    )
    await conn.execute(
        "insert into research.alpha_submission (alpha_id, submitted_at, job_id, is_run_id, stage, updated_at) "
        "values ($1, now(), gen_random_uuid(), $2, 'is', now())",
        aid, rid,
    )
    return aid, aid


async def _seed_point(
    conn,
    *,
    user_id: int,
    alpha_id: int | None = None,
    et_date: dt.date,
    points_awarded: int,
    points_raw: float | None = None,
    formula_version: str = "p3-v1",
    submitted_at: dt.datetime | None = None,
):
    if points_raw is None:
        points_raw = float(points_awarded)
    await conn.execute(
        """
        insert into challenge_points (
            user_id, et_date, points_raw, formula_version, created_at
        ) values ($1, $2, $3, $4, now())
        on conflict (user_id, et_date) do nothing
        """,
        user_id,
        et_date,
        points_raw,
        formula_version,
    )


async def _get_current_user_id(conn) -> int:
    uid = await conn.fetchval("select id from users where username = 'authedfixtureuser'")
    assert uid is not None, "authedfixtureuser not found in users table"
    return uid


async def test_me_returns_total_level_daily(authed_client, conn):
    me_id = await _get_current_user_id(conn)
    aid1, vid1 = await _seed_alpha_version(conn, me_id, "alpha-1")
    aid2, vid2 = await _seed_alpha_version(conn, me_id, "alpha-2")

    d1 = dt.date(2026, 10, 15)
    d2 = dt.date(2026, 10, 16)

    await _seed_point(conn, user_id=me_id, alpha_id=vid1, et_date=d1, points_awarded=1500)
    await _seed_point(conn, user_id=me_id, alpha_id=vid2, et_date=d2, points_awarded=600)

    resp = await authed_client.get("/api/v1/challenge/me")
    assert resp.status_code == 200
    body = resp.json()

    assert body["total"] == 2100
    assert body["level"] == "bronze"
    assert body["next_level"] == "silver"
    assert body["next_level_threshold"] == 5000
    assert body["rank"] == 1
    assert body["alpha_count"] == 2

    assert len(body["daily"]) == 2
    assert body["daily"][0] == {"et_date": "2026-10-16", "points": 600}
    assert body["daily"][1] == {"et_date": "2026-10-15", "points": 1500}

    assert len(body["ledger"]) == 2
    ledger_alpha_names = {row["alpha_name"] for row in body["ledger"]}
    assert ledger_alpha_names == {None}
    for row in body["ledger"]:
        assert "alpha_id" in row
        assert "alpha_name" in row
        assert "et_date" in row
        assert "points_awarded" in row
        assert "points_raw" in row
        assert "formula_version" in row
        assert "created_at" in row


async def test_leaderboard_ties_share_rank(authed_client, conn):
    u1 = await _seed_user(conn, "rank_user_1")
    u2 = await _seed_user(conn, "rank_user_2")
    u3 = await _seed_user(conn, "rank_user_3")

    _, v1 = await _seed_alpha_version(conn, u1, "a-1")
    _, v2 = await _seed_alpha_version(conn, u2, "a-2")
    _, v3 = await _seed_alpha_version(conn, u3, "a-3")

    d = dt.date(2026, 10, 16)
    await _seed_point(conn, user_id=u1, alpha_id=v1, et_date=d, points_awarded=500)
    await _seed_point(conn, user_id=u2, alpha_id=v2, et_date=d, points_awarded=500)
    await _seed_point(conn, user_id=u3, alpha_id=v3, et_date=d, points_awarded=300)

    resp = await authed_client.get("/api/v1/challenge/leaderboard")
    assert resp.status_code == 200
    body = resp.json()

    items = [it for it in body["items"] if it["user_id"] in (u1, u2, u3)]
    assert len(items) == 3

    assert items[0]["rank"] == 1
    assert items[0]["total"] == 500
    assert items[1]["rank"] == 1
    assert items[1]["total"] == 500
    assert items[2]["rank"] == 3
    assert items[2]["total"] == 300
    assert [it["alpha_count"] for it in items] == [1, 1, 1]

    if u1 < u2:
        assert items[0]["user_id"] == u1
        assert items[1]["user_id"] == u2
    else:
        assert items[0]["user_id"] == u2
        assert items[1]["user_id"] == u1


async def test_level_boundaries(authed_client, conn):
    u_silver = await _seed_user(conn, "user_exact_silver")
    u_gold = await _seed_user(conn, "user_exact_gold")

    _, v_silver = await _seed_alpha_version(conn, u_silver, "a-silver")
    _, v_gold = await _seed_alpha_version(conn, u_gold, "a-gold")

    d = dt.date(2026, 10, 16)
    await _seed_point(conn, user_id=u_silver, alpha_id=v_silver, et_date=d, points_awarded=10000)
    await _seed_point(conn, user_id=u_gold, alpha_id=v_gold, et_date=d, points_awarded=10001)

    resp = await authed_client.get("/api/v1/challenge/leaderboard")
    assert resp.status_code == 200
    body = resp.json()

    by_id = {it["user_id"]: it for it in body["items"]}
    assert by_id[u_silver]["total"] == 10000
    assert by_id[u_silver]["level"] == "silver"
    assert by_id[u_gold]["total"] == 10001
    assert by_id[u_gold]["level"] == "gold"


async def test_leaderboard_excludes_users_without_points(authed_client, conn):
    u_with_points = await _seed_user(conn, "u_with_points")
    u_empty = await _seed_user(conn, "u_empty")

    _, v = await _seed_alpha_version(conn, u_with_points, "a-points")
    d = dt.date(2026, 10, 16)
    await _seed_point(conn, user_id=u_with_points, alpha_id=v, et_date=d, points_awarded=100)

    resp = await authed_client.get("/api/v1/challenge/leaderboard")
    assert resp.status_code == 200
    body = resp.json()

    user_ids = {it["user_id"] for it in body["items"]}
    assert u_with_points in user_ids
    assert u_empty not in user_ids


async def test_pagination_and_query_params(authed_client, conn):
    me_id = await _get_current_user_id(conn)
    _, v1 = await _seed_alpha_version(conn, me_id, "me-alpha-1")
    _, v2 = await _seed_alpha_version(conn, me_id, "me-alpha-2")
    _, v3 = await _seed_alpha_version(conn, me_id, "me-alpha-3")

    d = dt.date(2026, 10, 16)
    await _seed_point(conn, user_id=me_id, alpha_id=v1, et_date=d, points_awarded=10)
    await _seed_point(conn, user_id=me_id, alpha_id=v2, et_date=d - dt.timedelta(days=1), points_awarded=20)
    await _seed_point(conn, user_id=me_id, alpha_id=v3, et_date=d - dt.timedelta(days=2), points_awarded=30)

    resp1 = await authed_client.get("/api/v1/challenge/me", params={"ledger_limit": 2, "ledger_offset": 0})
    assert resp1.status_code == 200
    b1 = resp1.json()
    assert len(b1["ledger"]) == 2

    resp2 = await authed_client.get("/api/v1/challenge/me", params={"ledger_limit": 2, "ledger_offset": 2})
    assert resp2.status_code == 200
    b2 = resp2.json()
    assert len(b2["ledger"]) == 1

    resp_lb = await authed_client.get("/api/v1/challenge/leaderboard", params={"limit": 1, "offset": 0})
    assert resp_lb.status_code == 200
    b_lb = resp_lb.json()
    assert len(b_lb["items"]) == 1
    assert b_lb["total"] >= 1


async def test_unauthenticated_requests_fail(client):
    resp_me = await client.get("/api/v1/challenge/me")
    assert resp_me.status_code == 401

    resp_lb = await client.get("/api/v1/challenge/leaderboard")
    assert resp_lb.status_code == 401
