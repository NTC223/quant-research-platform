from datetime import date, timedelta

import pytest
import pytest_asyncio

from app.db import alpha as alpha_repo
from app.db import runs as runs_repo

RUNS = "/api/v1/admins/resources/runs"
SUMMARY = "/api/v1/admins/resources/summary"


async def _alpha(conn, user_id: int, name: str):
    a, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=user_id, name=name, expression=f"close + {name}", settings={}
    )
    return a


async def _health(conn, alpha_id, trigger, outcome, cpu, wall, ram, days_ago=0):
    run = await runs_repo.create_run(conn, alpha_id=alpha_id, trigger_type=trigger)
    await conn.execute(
        "INSERT INTO research.alpha_health "
        "(run_id, cpu_usage_pct, ram_usage_mb, cpu_seconds, wall_seconds, worker_id, outcome, recorded_at) "
        "VALUES ($1, NULL, $2, $3, $4, 'w1', $5, now() - make_interval(days => $6))",
        run.id, ram, cpu, wall, outcome, days_ago,
    )
    return run.id


@pytest_asyncio.fixture
async def seeded(staff_client, conn):
    _, ua = await staff_client("res_user_a", None)
    _, ub = await staff_client("res_user_b", None)
    a1 = await _alpha(conn, ua, "a1")
    a2 = await _alpha(conn, ua, "a2")
    a3 = await _alpha(conn, ub, "a3")
    r = {}
    r[1] = await _health(conn, a1.id, "manual", "success", 10, 5, 100)
    r[2] = await _health(conn, a1.id, "os_validation", "oom", 20, 8, 300)
    r[3] = await _health(conn, a2.id, "manual", "timeout", 5, 5, None)
    r[4] = await _health(conn, a3.id, "manual", "success", 1, 1, 50)
    r[5] = await _health(conn, a3.id, "manual", "success", 99, 9, 9999, days_ago=10)
    return {"ua": ua, "ub": ub, "a1": a1.id, "a2": a2.id, "a3": a3.id, "runs": r}


@pytest.mark.asyncio
async def test_runs_forbidden_for_normal_and_moderator(staff_client):
    c_norm, _ = await staff_client("res_norm", None)
    c_mod, _ = await staff_client("res_mod", "moderator")
    assert (await c_norm.get(RUNS)).status_code == 403
    assert (await c_mod.get(RUNS)).status_code == 403
    assert (await c_mod.get(SUMMARY + "?group_by=user")).status_code == 403


@pytest.mark.asyncio
async def test_runs_lead_default_window_excludes_old(staff_client, seeded):
    lead, _ = await staff_client("res_lead", "lead")
    res = await lead.get(RUNS)
    assert res.status_code == 200
    ids = {i["run_id"] for i in res.json()["items"]}
    assert ids == {seeded["runs"][k] for k in (1, 2, 3, 4)}
    assert res.json()["total"] == 4
    item = next(i for i in res.json()["items"] if i["run_id"] == seeded["runs"][2])
    assert item["username"] == "res_user_a"
    assert item["outcome"] == "oom"
    assert item["trigger_type"] == "manual" or item["trigger_type"] == "os_validation"
    assert item["ram_usage_mb"] == 300.0


@pytest.mark.asyncio
async def test_runs_sort_ram_desc_nulls_last(staff_client, seeded):
    lead, _ = await staff_client("res_lead", "lead")
    res = await lead.get(RUNS + "?sort=ram")
    rams = [i["ram_usage_mb"] for i in res.json()["items"]]
    assert rams == [300.0, 100.0, 50.0, None]


@pytest.mark.asyncio
async def test_runs_filter_user_and_outcome(staff_client, seeded):
    lead, _ = await staff_client("res_lead", "lead")
    res = await lead.get(RUNS + f"?user_id={seeded['ua']}")
    assert {i["run_id"] for i in res.json()["items"]} == {seeded["runs"][k] for k in (1, 2, 3)}
    res = await lead.get(RUNS + f"?user_id={seeded['ua']}&outcome=oom")
    assert [i["run_id"] for i in res.json()["items"]] == [seeded["runs"][2]]
    res = await lead.get(RUNS + "?trigger_type=os_validation")
    assert [i["run_id"] for i in res.json()["items"]] == [seeded["runs"][2]]
    res = await lead.get(RUNS + f"?alpha_id={seeded['a3']}")
    assert [i["run_id"] for i in res.json()["items"]] == [seeded["runs"][4]]


@pytest.mark.asyncio
async def test_runs_explicit_window_includes_to_date(staff_client, seeded):
    lead, _ = await staff_client("res_lead", "lead")
    f = (date.today() - timedelta(days=11)).isoformat()
    t = (date.today() - timedelta(days=9)).isoformat()
    res = await lead.get(RUNS + f"?from={f}&to={t}")
    assert [i["run_id"] for i in res.json()["items"]] == [seeded["runs"][5]]


@pytest.mark.asyncio
async def test_runs_size_over_100_is_422(staff_client):
    lead, _ = await staff_client("res_lead", "lead")
    assert (await lead.get(RUNS + "?size=101")).status_code == 422


@pytest.mark.asyncio
async def test_summary_group_by_user(staff_client, seeded):
    lead, _ = await staff_client("res_lead", "lead")
    res = await lead.get(SUMMARY + "?group_by=user")
    assert res.status_code == 200
    body = res.json()
    assert body["group_by"] == "user"
    by = {i["label"]: i for i in body["items"]}
    a = by["res_user_a"]
    assert a["key"] == str(seeded["ua"]) or a["key"] == seeded["ua"]
    assert a["run_count"] == 3
    assert a["cpu_seconds_total"] == 35.0
    assert a["wall_seconds_total"] == 18.0
    assert a["oom_count"] == 1
    assert a["timeout_count"] == 1
    assert a["ram_mb_max"] == 300.0
    assert by["res_user_b"]["run_count"] == 1
    assert body["items"][0]["label"] == "res_user_a"


@pytest.mark.asyncio
async def test_summary_p95_ignores_null_ram(staff_client, seeded):
    lead, _ = await staff_client("res_lead", "lead")
    res = await lead.get(SUMMARY + "?group_by=user")
    a = next(i for i in res.json()["items"] if i["label"] == "res_user_a")
    assert a["ram_mb_p50"] == 200.0
    assert a["ram_mb_p95"] == 290.0


@pytest.mark.asyncio
async def test_summary_group_by_alpha_and_trigger(staff_client, seeded):
    lead, _ = await staff_client("res_lead", "lead")
    res = await lead.get(SUMMARY + "?group_by=alpha")
    assert {i["label"] for i in res.json()["items"]} == {"a1", "a2", "a3"}
    res = await lead.get(SUMMARY + "?group_by=trigger_type")
    by = {i["label"]: i for i in res.json()["items"]}
    assert by["manual"]["run_count"] == 3
    assert by["os_validation"]["run_count"] == 1
    res = await lead.get(SUMMARY + "?group_by=user&limit=1")
    assert len(res.json()["items"]) == 1


@pytest.mark.asyncio
async def test_summary_unknown_group_by_is_422(staff_client):
    lead, _ = await staff_client("res_lead", "lead")
    assert (await lead.get(SUMMARY + "?group_by=bogus")).status_code == 422
    assert (await lead.get(SUMMARY)).status_code == 422


@pytest.mark.asyncio
async def test_from_after_to_is_422(staff_client):
    lead, _ = await staff_client("res_lead", "lead")
    q = "?from=2026-11-10&to=2026-11-01"
    assert (await lead.get(RUNS + q)).status_code == 422
    assert (await lead.get(SUMMARY + q + "&group_by=user")).status_code == 422
