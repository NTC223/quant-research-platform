import datetime as dt

import pytest

from app.db import alpha as alpha_repo
from app.db import run_result as bi_repo
from app.db import runs as runs_repo
from app.db.users import upsert_user_from_claims

_FIXTURE_CLAIMS = {
    "sub": "authed-fixture-sub",
    "email": "authed-fixture@example.com",
    "preferred_username": "authedfixtureuser",
    "email_verified": True,
}

_BACKTEST_ROW = {
    "sharpe": 1.5, "returns": 0.2, "mdd": -0.1, "turnover": 0.3,
    "volatility": 0.15,
    "daily_returns": {
        "dates": ["2021-01-01", "2021-01-02", "2021-01-03"],
        "values": [100.0, -50.0, 200.0],
    },
    "fitness": 2.75, "margin": 0.04,
    "yearly_metrics": {"2021": {"sharpe": 1.5, "returns": 0.2, "max_drawdown": -0.1}},
}


async def _seed_alpha_with_backtest_info(conn, *, name: str) -> tuple[int, int]:
    owner = await upsert_user_from_claims(conn, _FIXTURE_CLAIMS)
    alpha, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=owner.id, name=name, description=None, tags=[],
        expression="close", settings={"universe": "STUB5", "book_size": 20_000_000.0},
    )
    run = await runs_repo.create_run(
        conn, alpha_id=alpha.id, universe="STUB5",
        backtest_start_date=dt.date(2021, 1, 1), backtest_end_date=dt.date(2021, 12, 31),
        settings={"book_size": 20_000_000.0}, trigger_type="manual",
    )
    await runs_repo.set_status(conn, run.id, "success")
    await bi_repo.upsert_result(conn, run_id=run.id, alpha_id=alpha.id, row=dict(_BACKTEST_ROW))
    return alpha.id, run.id


@pytest.mark.asyncio
async def test_alpha_response_exposes_fitness_margin_yearly(authed_client, conn):
    alpha_id, _ = await _seed_alpha_with_backtest_info(conn, name="metrics-alpha")

    r = await authed_client.get(f"/api/v1/alphas/{alpha_id}")
    assert r.status_code == 200
    metrics = r.json()["metrics"]
    assert metrics["fitness"] == 2.75
    assert metrics["margin"] == 0.04
    assert metrics["fitness_rating"] == "Spectacular"
    assert metrics["yearly_metrics"] == _BACKTEST_ROW["yearly_metrics"]
    assert metrics["turnover"] == 0.3
    assert metrics["daily_returns"] == _BACKTEST_ROW["daily_returns"]
    assert metrics["universe"] == "STUB5"
    assert metrics["book_size"] == 20_000_000.0


@pytest.mark.asyncio
async def test_alpha_list_with_populated_metrics_does_not_500(authed_client, conn):
    await _seed_alpha_with_backtest_info(conn, name="list-metrics-alpha")

    r = await authed_client.get("/api/v1/alphas/")
    assert r.status_code == 200
    items = r.json()["items"]
    matched = [i for i in items if i["name"] == "list-metrics-alpha"]
    assert len(matched) == 1
    assert matched[0]["metrics"]["fitness"] == 2.75


@pytest.mark.asyncio
async def test_exclude_status_filters_out_submitted_for_unsubmitted_tab(authed_client, conn):
    body_draft = {"name": "tab-draft", "raw_code": "alpha = rank(close);", "code": {}, "tags": []}
    body_submitted = {"name": "tab-submitted", "raw_code": "alpha = rank(open);", "code": {}, "tags": []}
    r1 = await authed_client.post("/api/v1/alphas/", json=body_draft)
    r2 = await authed_client.post("/api/v1/alphas/", json=body_submitted)
    assert r1.status_code == 201 and r2.status_code == 201
    aid2 = r2.json()["id"]
    rid2 = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) values ($1, 'manual', 'success') returning id",
        aid2,
    )
    await conn.execute(
        "insert into research.alpha_submission (alpha_id, submitted_at, job_id, is_run_id, stage, updated_at) "
        "values ($1, now(), gen_random_uuid(), $2, 'is', now())",
        aid2, rid2,
    )

    r = await authed_client.get("/api/v1/alphas/", params={"exclude_status": "submitted"})
    assert r.status_code == 200
    names = {i["name"] for i in r.json()["items"]}
    assert "tab-draft" in names
    assert "tab-submitted" not in names


@pytest.mark.asyncio
async def test_simulation_result_exposes_fitness_margin_yearly(authed_client, conn):
    _, run_id = await _seed_alpha_with_backtest_info(conn, name="metrics-alpha-2")

    r = await authed_client.get(f"/api/v1/simulations/{run_id}/result")
    assert r.status_code == 200
    body = r.json()
    assert body["fitness"] == 2.75
    assert body["margin"] == 0.04
    assert body["fitness_rating"] == "Spectacular"
    assert body["yearly_metrics"] == _BACKTEST_ROW["yearly_metrics"]


@pytest.mark.asyncio
async def test_simulation_result_equity_curve_computed_from_daily_returns(authed_client, conn):
    _, run_id = await _seed_alpha_with_backtest_info(conn, name="equity-curve-alpha")

    r = await authed_client.get(f"/api/v1/simulations/{run_id}/result")
    assert r.status_code == 200
    body = r.json()
    eq = body["equity_curve"]
    assert eq["dates"] == ["2021-01-01", "2021-01-02", "2021-01-03"]
    assert eq["values"] == [20000100.0, 20000050.0, 20000250.0]
    book = 20_000_000.0
    for i in range(3):
        assert eq["values"][i] == book + sum(_BACKTEST_ROW["daily_returns"]["values"][: i + 1])
    assert body["total_trades"] == 0
