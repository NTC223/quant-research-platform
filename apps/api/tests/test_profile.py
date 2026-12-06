import datetime as dt
import sys
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

import pytest
from conftest import make_test_token

from app.db import alpha as alpha_repo
from app.db import runs as runs_repo


def _auth(sub, username):
    return {"Authorization": "Bearer " + make_test_token(
        sub=sub, email=f"{username}@example.com", username=username)}


async def _me(client, sub, username):
    h = _auth(sub, username)
    r = await client.get("/api/v1/auth/me", headers=h)
    assert r.status_code == 200
    return h, r.json()["id"]


PHOTO = "/api/v1/community/uploads/3f2b8c1e-5a4d-4e6f-9b7a-1c2d3e4f5a6b.png"
BASIC = {
    "first_name": "Minh", "last_name": "Anh", "legal_name": "Pham Thi Minh Anh",
    "phone": "+84942364996", "sms_consent": True, "gender": "female",
    "photo_url": PHOTO, "show_photo": True, "show_name": False,
}


@pytest.mark.asyncio
async def test_profile_requires_auth(client):
    for method, path in [("get", "/api/v1/profile"), ("get", "/api/v1/profile/performance")]:
        assert (await getattr(client, method)(path)).status_code == 401
    assert (await client.put("/api/v1/profile/basic", json=BASIC)).status_code == 401


@pytest.mark.asyncio
async def test_get_profile_new_user_returns_defaults_and_public_id_without_writing(client, conn):
    h, uid = await _me(client, "kc-pf-1", "pf_one")
    r = await client.get("/api/v1/profile", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["public_id"] == f"MP{uid:05d}"
    assert body["username"] == "pf_one"
    assert body["first_name"] is None and body["show_photo"] is False
    assert await conn.fetchval("select count(*) from user_profiles where user_id = $1", uid) == 0


@pytest.mark.asyncio
async def test_put_sections_roundtrip_and_do_not_overwrite_each_other(client):
    h, _ = await _me(client, "kc-pf-2", "pf_two")
    assert (await client.put("/api/v1/profile/basic", json=BASIC, headers=h)).status_code == 200
    r = await client.put("/api/v1/profile/location", json={"country": "Vietnam", "city": "Hanoi"}, headers=h)
    assert r.status_code == 200
    edu = {"university": "PTIT", "degree": "Bachelor's Degree", "graduation_year": 2027,
           "major": "IT", "gpa": 3.5, "max_gpa": 4.0, "is_stem": True}
    assert (await client.put("/api/v1/profile/education", json=edu, headers=h)).status_code == 200
    r = await client.put("/api/v1/profile/employment", json={"is_employed": False}, headers=h)
    body = r.json()
    assert body["first_name"] == "Minh" and body["country"] == "Vietnam"
    assert body["university"] == "PTIT" and body["gpa"] == 3.5 and body["is_employed"] is False
    assert (await client.get("/api/v1/profile", headers=h)).json()["city"] == "Hanoi"


@pytest.mark.asyncio
async def test_profiles_are_isolated_between_users(client):
    ha, _ = await _me(client, "kc-pf-3a", "pf_a")
    hb, _ = await _me(client, "kc-pf-3b", "pf_b")
    await client.put("/api/v1/profile/location", json={"country": "Vietnam", "city": "Hanoi"}, headers=ha)
    assert (await client.get("/api/v1/profile", headers=hb)).json()["country"] is None


@pytest.mark.asyncio
async def test_body_cannot_carry_user_id(client):
    h, _ = await _me(client, "kc-pf-4", "pf_four")
    r = await client.put("/api/v1/profile/location", json={"country": "X", "city": "Y", "user_id": 1}, headers=h)
    assert r.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("path,body", [
    ("basic", {**BASIC, "phone": "0942364996"}),
    ("basic", {**BASIC, "phone": "+84 942"}),
    ("basic", {**BASIC, "photo_url": "https://evil.example/x.png"}),
    ("basic", {**BASIC, "photo_url": "javascript:alert(1)"}),
    ("basic", {**BASIC, "photo_url": "/api/v1/community/uploads/../../users/me"}),
    ("basic", {**BASIC, "photo_url": "/api/v1/community/uploads/a.png"}),
    ("basic", {**BASIC, "photo_url": PHOTO + "/x"}),
    ("basic", {**BASIC, "gender": "robot"}),
    ("education", {"university": "U", "degree": None, "graduation_year": 1900, "major": None,
                   "gpa": None, "max_gpa": None, "is_stem": None}),
    ("education", {"university": "U", "degree": None, "graduation_year": None, "major": None,
                   "gpa": 4.5, "max_gpa": 4.0, "is_stem": None}),
    ("location", {"country": "x" * 101, "city": None}),
])
async def test_validation_rejects_bad_input(client, path, body):
    h, _ = await _me(client, "kc-pf-5", "pf_five")
    assert (await client.put(f"/api/v1/profile/{path}", json=body, headers=h)).status_code == 422


@pytest.mark.asyncio
async def test_empty_strings_are_stored_as_null(client):
    h, _ = await _me(client, "kc-pf-6", "pf_six")
    r = await client.put("/api/v1/profile/location", json={"country": "", "city": "  "}, headers=h)
    assert r.status_code == 200 and r.json()["country"] is None and r.json()["city"] is None


async def _seed_runs(conn, uid, n_today, n_yesterday):
    a, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=uid, name="perf", description=None, tags=[], expression="close", settings={})
    now = dt.datetime.now(dt.timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    for when in [now] * n_today + [now - dt.timedelta(days=1)] * n_yesterday:
        r = await runs_repo.create_run(
            conn, alpha_id=a.id, universe="STUB5", backtest_start_date=dt.date(2020, 1, 1),
            backtest_end_date=dt.date(2020, 12, 31), settings={}, trigger_type="manual")
        await conn.execute("update alpha_runs set created_at = $2 where id = $1", r.id, when)


@pytest.mark.asyncio
async def test_performance_returns_series_and_six_summary_rows(client, conn):
    h, uid = await _me(client, "kc-pf-7", "pf_seven")
    await conn.execute("update users set created_at = now() - interval '30 days' where id = $1", uid)
    await _seed_runs(conn, uid, n_today=2, n_yesterday=1)
    r = await client.get("/api/v1/profile/performance", headers=h)
    assert r.status_code == 200
    body = r.json()
    sim = body["simulated"]
    assert [row["key"] for row in sim["summary"]] == [
        "displayed_period", "yesterday", "current_period", "previous_period", "year_to_date", "total"]
    by_key = {row["key"]: row["count"] for row in sim["summary"]}
    assert by_key["yesterday"] == 1 and by_key["total"] == 3
    assert sum(d["count"] for d in sim["by_day"]) == 3
    assert body["submitted"]["by_day"] == [] and all(r["count"] == 0 for r in body["submitted"]["summary"])
    assert body["from_date"] <= body["to_date"]


@pytest.mark.asyncio
@pytest.mark.parametrize("query", [
    "from=2026-10-05&to=2026-10-01",
    "from=2015-01-01&to=2026-10-01",
])
async def test_performance_rejects_bad_ranges(client, query):
    h, _ = await _me(client, "kc-pf-8", "pf_eight")
    assert (await client.get(f"/api/v1/profile/performance?{query}", headers=h)).status_code == 422


@pytest.mark.asyncio
async def test_password_route_is_gone(client):
    h, _ = await _me(client, "kc-pw-gone", "pw_gone")
    r = await client.post("/api/v1/profile/password", json={}, headers=h)
    assert r.status_code in (404, 405)


PUBLIC_KEYS = {"username", "full_name", "member_since", "last_activity_at",
               "post_count", "comment_count", "vote_count", "photo_url"}


@pytest.mark.asyncio
async def test_public_profile_photo_follows_show_photo_and_leaks_no_pii(client):
    ha, _ = await _me(client, "kc-pub-a", "pub_a")
    hb, _ = await _me(client, "kc-pub-b", "pub_b")
    await client.put("/api/v1/profile/basic", json={**BASIC, "show_photo": False}, headers=ha)
    r = await client.get("/api/v1/community/users/pub_a", headers=hb)
    assert r.status_code == 200 and r.json()["photo_url"] is None
    await client.put("/api/v1/profile/basic", json={**BASIC, "show_photo": True}, headers=ha)
    r = await client.get("/api/v1/community/users/pub_a", headers=hb)
    body = r.json()
    assert body["photo_url"] == PHOTO
    assert set(body) == PUBLIC_KEYS
    flat = str(body)
    assert "+84942364996" not in flat and "Pham Thi Minh Anh" not in flat


@pytest.mark.asyncio
async def test_bad_phone_message_tells_the_user_the_expected_format(client):
    h, _ = await _me(client, "kc-pf-9", "pf_nine")
    r = await client.put("/api/v1/profile/basic", json={**BASIC, "phone": "0942364996"}, headers=h)
    assert r.status_code == 422
    msg = r.json()["detail"][0]["msg"]
    assert "international format" in msg and "+84942364996" in msg and "pattern" not in msg


@pytest.mark.asyncio
async def test_other_validation_errors_keep_the_default_shape_with_input(client):
    h, _ = await _me(client, "kc-pf-10", "pf_ten")
    r = await client.put("/api/v1/profile/employment", json={"is_employed": "maybe"}, headers=h)
    assert r.status_code == 422 and "input" in r.json()["detail"][0]


@pytest.mark.asyncio
async def test_performance_total_includes_activity_before_account_creation(client, conn):
    h, uid = await _me(client, "kc-pf-11", "pf_eleven")
    await _seed_runs(conn, uid, n_today=1, n_yesterday=1)
    r = await client.get("/api/v1/profile/performance", headers=h)
    assert r.status_code == 200
    total = {x["key"]: x for x in r.json()["simulated"]["summary"]}["total"]
    assert total["count"] == 2


@pytest.mark.asyncio
async def test_performance_with_only_to_in_the_past_is_not_rejected(client):
    h, _ = await _me(client, "kc-pf-12", "pf_twelve")
    r = await client.get("/api/v1/profile/performance?to=2020-06-01", headers=h)
    assert r.status_code == 200
    assert r.json()["from_date"] == r.json()["to_date"] == "2020-06-01"
