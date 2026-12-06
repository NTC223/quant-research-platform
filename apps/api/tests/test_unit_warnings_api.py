import datetime as dt

import pytest

from app.db import alpha as alpha_repo
from app.db import run_result as bi_repo
from app.db import runs as runs_repo
from app.db.users import upsert_user_from_claims
from app.services.dsl import compile_and_wrap, extract_unit_warnings

MSG = ('Incompatible unit for input of "subtract" at index 1, '
       'expected "Unit[CSPrice:1]", found "Unit[CSPrice:1,CSShare:1]"')

_FIXTURE_CLAIMS = {
    "sub": "authed-fixture-sub",
    "email": "authed-fixture@example.com",
    "preferred_username": "authedfixtureuser",
    "email_verified": True,
}


def test_extract_unit_warnings_reads_artifact_not_top_level_diagnostics():
    params = {"diagnostics": [{"message": "compile error"}],
              "artifact": {"diagnostics": [{"severity": "warning", "message": "w"}]}}
    assert extract_unit_warnings(params) == [{"severity": "warning", "message": "w"}]


@pytest.mark.parametrize("params", [None, {}, {"expr": "close"}, {"is_valid": False, "diagnostics": [{"code": "PARSE_ERROR"}]},
                                    {"artifact": {}}, {"artifact": {"diagnostics": None}}])
def test_extract_unit_warnings_tolerates_old_or_invalid_shapes(params):
    assert extract_unit_warnings(params) == []


def test_compile_and_wrap_returns_warnings_and_stays_valid():
    wrapped = compile_and_wrap("alpha = close - volume;", alpha_id="1")
    assert wrapped["is_valid"] is True
    assert [w["message"] for w in wrapped["warnings"]] == [MSG]
    assert wrapped["diagnostics"] == []
    assert wrapped["artifact"]["diagnostics"] == wrapped["warnings"]


def test_compile_and_wrap_invalid_has_empty_warnings():
    wrapped = compile_and_wrap("alpha = rank(", alpha_id="1")
    assert wrapped["is_valid"] is False and wrapped["warnings"] == []


async def test_validate_endpoint_returns_warnings(authed_client):
    r = await authed_client.post("/api/v1/alphas/validate", json={"raw_code": "close - volume"})
    assert r.status_code == 200
    body = r.json()
    assert body["is_valid"] is True
    assert [w["message"] for w in body["warnings"]] == [MSG]


async def _seed_run(conn, *, name: str, code: dict) -> int:
    import json
    owner = await upsert_user_from_claims(conn, _FIXTURE_CLAIMS)
    alpha, _ = await alpha_repo.create_or_get_alpha(conn, user_id=owner.id, name=name,
                                           tags=[], expression=f"close - volume_{name}", settings={})
    await conn.execute(
        "UPDATE research.alpha SET compiled_artifact = $2 WHERE id = $1",
        alpha.id, json.dumps(code),
    )
    run = await runs_repo.create_run(
        conn, alpha_id=alpha.id, universe="STUB5",
        backtest_start_date=dt.date(2021, 1, 1), backtest_end_date=dt.date(2021, 12, 31),
        settings={}, trigger_type="manual")
    await runs_repo.set_status(conn, run.id, "success")
    await bi_repo.upsert_result(conn, run_id=run.id, alpha_id=alpha.id, row={
        "sharpe": 1.0, "returns": 0.1, "mdd": -0.1, "volatility": 0.1,
        "daily_returns": {"dates": [], "values": []}})
    return run.id


async def test_simulation_result_exposes_unit_warnings(authed_client, conn):
    run_id = await _seed_run(conn, name="unit-warn", code=compile_and_wrap("close - volume", alpha_id="x"))
    r = await authed_client.get(f"/api/v1/simulations/{run_id}/result")
    assert r.status_code == 200
    assert [w["message"] for w in r.json()["unit_warnings"]] == [MSG]


async def test_simulation_result_old_artifact_shape_gives_empty_list(authed_client, conn):
    run_id = await _seed_run(conn, name="unit-legacy", code={"expr": "close"})
    r = await authed_client.get(f"/api/v1/simulations/{run_id}/result")
    assert r.status_code == 200
    assert r.json()["unit_warnings"] == []
