from __future__ import annotations

import json

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _make_alpha(client: AsyncClient, conn, name: str, expr: str, *, sharpe=None, returns=None,
                      turnover=None, tags=None):
    r = await client.post(
        "/api/v1/alphas/",
        json={"name": name, "code": {"type": "expression", "value": expr}, "raw_code": expr,
              "tags": tags or []},
    )
    assert r.status_code in (200, 201), r.text
    alpha_id = r.json()["id"]
    if sharpe is not None:
        run_id = await conn.fetchval(
            "insert into alpha_runs (alpha_id, trigger_type, status) values ($1, 'manual', 'success') returning id",
            alpha_id,
        )
        await conn.execute(
            "insert into research.run_result (run_id, sharpe, returns, turnover, mdd) values ($1, $2, $3, $4, -0.2)",
            run_id, sharpe, returns, turnover,
        )
    return alpha_id


async def _names(client: AsyncClient, filters, **extra) -> tuple[set[str], int]:
    resp = await client.get("/api/v1/alphas/", params={"filters": json.dumps(filters), "size": 100, **extra})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {i["name"] for i in body["items"]}, body["total"]


async def test_filter_by_metric_operators_and_total(authed_client, conn):
    await _make_alpha(authed_client, conn, "F-low", "close", sharpe=0.5, returns=0.01, turnover=0.1)
    await _make_alpha(authed_client, conn, "F-mid", "open", sharpe=1.5, returns=0.05, turnover=0.3)
    await _make_alpha(authed_client, conn, "F-high", "high", sharpe=2.5, returns=0.09, turnover=0.5)

    names, total = await _names(authed_client, [{"field": "sharpe", "op": "gt", "value": 1}])
    assert names == {"F-mid", "F-high"} and total == 2

    names, _ = await _names(authed_client, [{"field": "sharpe", "op": "between", "value": [1, 2]}])
    assert names == {"F-mid"}

    names, _ = await _names(authed_client, [
        {"field": "sharpe", "op": "gte", "value": 1.5},
        {"field": "turnover", "op": "lt", "value": 0.4},
    ])
    assert names == {"F-mid"}


async def test_filter_text_tag_and_settings(authed_client, conn):
    await _make_alpha(authed_client, conn, "Momentum A", "close", tags=["mom", "x"])
    await _make_alpha(authed_client, conn, "Value B", "open", tags=["val"])

    names, _ = await _names(authed_client, [{"field": "name", "op": "contains", "value": "momentum"}])
    assert names == {"Momentum A"}

    names, _ = await _names(authed_client, [{"field": "tag", "op": "in", "value": ["val", "zzz"]}])
    assert names == {"Value B"}

    names, _ = await _names(authed_client, [{"field": "region", "op": "in", "value": ["USA"]}])
    assert {"Momentum A", "Value B"} <= names
    names, _ = await _names(authed_client, [{"field": "region", "op": "in", "value": ["EUR"]}])
    assert names == set()


async def test_filter_date_and_invalid(authed_client, conn):
    await _make_alpha(authed_client, conn, "Dated", "close")
    names, _ = await _names(authed_client, [{"field": "date_created", "op": "gte", "value": "2000-01-01"}])
    assert "Dated" in names
    names, _ = await _names(authed_client, [{"field": "date_created", "op": "lt", "value": "2000-01-01"}])
    assert "Dated" not in names

    for bad in (
        [{"field": "nope", "op": "eq", "value": 1}],
        [{"field": "sharpe", "op": "contains", "value": "x"}],
        [{"field": "sharpe", "op": "between", "value": [1]}],
        [{"field": "date_created", "op": "eq", "value": "không-phải-ngày"}],
    ):
        resp = await authed_client.get("/api/v1/alphas/", params={"filters": json.dumps(bad)})
        assert resp.status_code == 422, bad
    resp = await authed_client.get("/api/v1/alphas/", params={"filters": "không phải json"})
    assert resp.status_code == 422


async def test_filter_values_are_parameterized(authed_client, conn):
    await _make_alpha(authed_client, conn, "Safe", "close")
    names, _ = await _names(authed_client, [{"field": "name", "op": "contains", "value": "x'; DROP TABLE research.alpha; --"}])
    assert names == set()
    names, _ = await _names(authed_client, [{"field": "name", "op": "contains", "value": "Safe"}])
    assert names == {"Safe"}


async def test_filter_options_lists_real_values(authed_client, conn):
    await _make_alpha(authed_client, conn, "Opt", "close", tags=["alpha-tag"])
    resp = await authed_client.get("/api/v1/alphas/filter-options")
    assert resp.status_code == 200
    body = resp.json()
    assert "alpha-tag" in body["tag"]
    assert body["region"] == ["USA"] and body["type"] == ["Regular"]
    assert "draft" in body["status"]
