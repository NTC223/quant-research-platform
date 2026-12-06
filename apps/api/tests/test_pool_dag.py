import datetime as dt
import json
import os
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from alpha_dsl import compile_alpha, load_catalog_dir
from app.api.v1 import build_api_router
from app.db import alpha as alpha_repo
from app.db import users as users_repo
from app.db.pool import get_conn
from app.services import pool_dag_service
from app.services.pool_dag_service import node_label

CATALOG = load_catalog_dir(Path(os.environ["FIELDS_CONFIG_DIR"]))
D = dt.date(2026, 10, 29)
USER = {"X-Auth-Request-User": "staff-1", "X-Auth-Request-Preferred-Username": "staff"}
EXPR_A = "rank(ts_mean(close, 5))"
EXPR_B = "ts_mean(close, 5) - close"
EXPR_C = "ts_delta(close, 5)"


def _dag(expr: str) -> dict:
    return compile_alpha(expr, field_catalog=CATALOG).to_dict()


def _id_of(expr: str, key_prefix: str, ref: str | None = None) -> str:
    for node in _dag(expr)["dag"]["nodes"]:
        if node["key"].startswith(key_prefix) and (ref is None or node.get("ref") == ref):
            return node["id"]
    raise AssertionError(f"{expr}: không có {key_prefix} {ref}")


async def _seed_alpha(conn, name: str, expr: str, status: str = "live") -> int:
    user = await users_repo.create_user(conn, email=f"{name}@e.com", username=f"u_{name}")
    alpha, _ = await alpha_repo.create_or_get_alpha(conn, user_id=user.id, name=name, description=None, tags=[], expression=expr, settings={"expr": expr})
    if status == "live":
        await conn.execute(
            "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on) VALUES ($1, CURRENT_DATE, now(), NULL) ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL",
            alpha.id,
        )
    elif status == "decommissioned":
        await conn.execute(
            "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on) VALUES ($1, CURRENT_DATE, now(), CURRENT_DATE) ON CONFLICT (alpha_id) DO UPDATE SET left_on = CURRENT_DATE",
            alpha.id,
        )
    return alpha.id


async def _seed_night(conn, alpha_ids: list[int], *, state: str = "open", d: dt.date = D) -> None:
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $2, $3) "
        "ON CONFLICT (session_d) DO UPDATE SET trade_date = EXCLUDED.trade_date, state = EXCLUDED.state",
        d, d + dt.timedelta(days=1), state,
    )
    await conn.execute(
        "INSERT INTO pool.night_run (session_d, run_no, kind, build_id) "
        "VALUES ($1, 1, 'partial', 'b1'), ($1, 2, 'partial', 'b2') "
        "ON CONFLICT (session_d, run_no) DO NOTHING",
        d,
    )
    for aid in alpha_ids:
        await conn.execute(
            "INSERT INTO pool.night_alpha (session_d, alpha_id) VALUES ($1, $2) "
            "ON CONFLICT (session_d, alpha_id) DO NOTHING",
            d, aid,
        )


async def _seed_node(conn, node_id: str, state: str, *, run_no: int = 2, batch_no: int | None = None,
                     waiting_on: dict | None = None, error: str | None = None) -> None:
    await conn.execute(
        "INSERT INTO pool.night_run (session_d, run_no, kind, build_id) VALUES ($1, $2, 'partial', 'b') "
        "ON CONFLICT (session_d, run_no) DO NOTHING",
        D, run_no,
    )
    if batch_no is not None:
        await conn.execute(
            "INSERT INTO pool.night_batch (session_d, run_no, batch_no, est_ram_gb, state) "
            "VALUES ($1, $2, $3, 0.1, 'planned') "
            "ON CONFLICT (session_d, run_no, batch_no) DO NOTHING",
            D, run_no, batch_no,
        )
    await conn.execute(
        "INSERT INTO pool.night_node (session_d, node_id, state, waiting_on, error, run_no, batch_no) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7) "
        "ON CONFLICT (session_d, node_id) DO UPDATE SET state = EXCLUDED.state, waiting_on = EXCLUDED.waiting_on, "
        "error = EXCLUDED.error, run_no = EXCLUDED.run_no, batch_no = EXCLUDED.batch_no",
        D, node_id, state, waiting_on or {}, error, run_no, batch_no,
    )


async def _seed_batch(conn, batch_no: int, state: str, *, run_no: int = 2, error: str | None = None, alpha_ids: list[int] = ()) -> None:
    await conn.execute(
        "INSERT INTO pool.night_run (session_d, run_no, kind, build_id) VALUES ($1, $2, 'partial', 'b') "
        "ON CONFLICT (session_d, run_no) DO NOTHING",
        D, run_no,
    )
    await conn.execute(
        "INSERT INTO pool.night_batch (session_d, run_no, batch_no, est_ram_gb, state, error) "
        "VALUES ($1, $2, $3, 0.1, $4, $5) "
        "ON CONFLICT (session_d, run_no, batch_no) DO UPDATE SET state = EXCLUDED.state, error = EXCLUDED.error",
        D, run_no, batch_no, state, error,
    )
    for aid in alpha_ids:
        await conn.execute(
            "INSERT INTO pool.night_alpha (session_d, alpha_id) VALUES ($1, $2) "
            "ON CONFLICT (session_d, alpha_id) DO NOTHING",
            D, aid,
        )
        await conn.execute(
            "INSERT INTO pool.night_batch_alpha (session_d, run_no, batch_no, alpha_id) "
            "VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (session_d, run_no, batch_no, alpha_id) DO NOTHING",
            D, run_no, batch_no, aid,
        )


@pytest_asyncio.fixture
async def api(conn):
    pool_dag_service.clear_cache()
    app = FastAPI()
    app.include_router(build_api_router(pool_dag_only=True), prefix="/api/v1")

    async def override_get_conn():
        yield conn

    app.dependency_overrides[get_conn] = override_get_conn
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t", headers=USER) as client:
        yield client


@pytest_asyncio.fixture
async def night(conn):
    ids = [await _seed_alpha(conn, n, e) for n, e in (("alpha-a", EXPR_A), ("alpha-b", EXPR_B), ("alpha-c", EXPR_C))]
    await _seed_night(conn, ids)
    return ids


@pytest.mark.asyncio
async def test_requires_portal_user(api, night):
    resp = await api.get(f"/api/v1/pool-dag/nights/{D}", headers={"X-Auth-Request-User": ""})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_nights_newest_first(api, conn, night):
    await _seed_night(conn, night, state="closed", d=D - dt.timedelta(days=1))
    resp = await api.get("/api/v1/pool-dag/nights")
    assert resp.status_code == 200
    assert resp.json() == [
        {"session_d": str(D), "state": "open"},
        {"session_d": str(D - dt.timedelta(days=1)), "state": "closed"},
    ]


@pytest.mark.asyncio
async def test_summary_exposes_skipped_alphas(api, conn, night):
    uid = await conn.fetchval("SELECT user_id FROM research.alpha WHERE id = $1", night[0])
    await conn.execute(
        "INSERT INTO research.alpha (id, user_id, name, expression, settings) VALUES (101, $1, 'skipped-101', 'close', '{}') ON CONFLICT (id) DO NOTHING",
        uid,
    )
    await conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on) VALUES (101, CURRENT_DATE) ON CONFLICT (alpha_id) DO NOTHING",
    )
    await conn.execute(
        "INSERT INTO pool.night_alpha (session_d, alpha_id, skipped_est_ram_gb) VALUES ($1, 101, 20.5) "
        "ON CONFLICT (session_d, alpha_id) DO UPDATE SET skipped_est_ram_gb = EXCLUDED.skipped_est_ram_gb",
        D,
    )
    body = (await api.get(f"/api/v1/pool-dag/nights/{D}")).json()
    assert body["skipped_alphas"] == {"101": 20.5}


@pytest.mark.asyncio
async def test_missing_night_404(api):
    assert (await api.get("/api/v1/pool-dag/nights/2020-01-01")).status_code == 404


@pytest.mark.asyncio
async def test_summary_counts_and_saving_ratio(api, conn, night):
    close = _id_of(EXPR_A, "field:", "close")
    await _seed_node(conn, close, "computed")
    await _seed_node(conn, _id_of(EXPR_A, "call:", "ts_mean"), "computed", batch_no=1)
    await _seed_node(conn, _id_of(EXPR_C, "call:", "ts_delta"), "waiting",
                     waiting_on={"families": {"fundamental": "2026-10-28"}, "fields": ["net_income"]})
    await _seed_batch(conn, 0, "done", alpha_ids=night[:2])
    await _seed_batch(conn, 1, "planned", alpha_ids=night[2:])

    body = (await api.get(f"/api/v1/pool-dag/nights/{D}")).json()

    assert body["state"] == "open" and body["held"] is False
    assert body["partial_runs"] == 2 and body["current_run_no"] == 2
    assert (body["batches_done"], body["batches_total"]) == (1, 2)
    assert (body["merged_nodes"], body["unmerged_nodes"]) == (5, 8)
    assert body["saving_ratio"] == pytest.approx(1 - 5 / 8)
    assert body["node_counts"] == {"computed": 2, "waiting": 1, "failed": 0, "not_run": 0, "pending": 2}
    assert body["waiting_families"] == {"fundamental": "2026-10-28"}
    assert body["alpha_counts"] == {"failed": 0, "waiting": 1, "pending": 2, "done": 0}
    assert body["stopped_batches"] == []


@pytest.mark.asyncio
async def test_summary_stopped_batches(api, conn, night):
    failed = _id_of(EXPR_A, "call:", "rank")
    other = _id_of(EXPR_B, "binary:")
    await _seed_node(conn, failed, "failed", batch_no=3, error="ZeroDivisionError: chia 0")
    await _seed_node(conn, other, "not_run", batch_no=3)
    await _seed_batch(conn, 3, "failed", error="NodeEvaluationError: node", alpha_ids=night)

    body = (await api.get(f"/api/v1/pool-dag/nights/{D}")).json()

    assert body["stopped_batches"] == [{
        "run_no": 2, "batch_no": 3, "failed_node_id": failed, "failed_node_label": f"output #{night[0]}",
        "not_run_count": 1, "error": "NodeEvaluationError: node",
    }]


@pytest.mark.asyncio
async def test_summary_phase_a_failure_without_node(api, conn, night):
    await _seed_node(conn, _id_of(EXPR_A, "call:", "ts_mean"), "not_run", error="OSError: mart hỏng")
    body = (await api.get(f"/api/v1/pool-dag/nights/{D}")).json()
    assert body["stopped_batches"] == [{
        "run_no": 2, "batch_no": None, "failed_node_id": None, "failed_node_label": None,
        "not_run_count": 1, "error": "OSError: mart hỏng",
    }]


@pytest.mark.asyncio
async def test_alphas_sorted_by_attention(api, conn, night):
    a, b, c = night
    await _seed_node(conn, _id_of(EXPR_C, "call:", "ts_delta"), "failed", batch_no=1, error="x")
    await _seed_node(conn, _id_of(EXPR_B, "binary:"), "waiting", waiting_on={"families": {"macro": None}, "fields": []})
    for nid in (_id_of(EXPR_A, "field:"), _id_of(EXPR_A, "call:", "ts_mean"), _id_of(EXPR_A, "call:", "rank")):
        await _seed_node(conn, nid, "computed", batch_no=1)

    body = (await api.get(f"/api/v1/pool-dag/nights/{D}/alphas")).json()

    assert [(i["alpha_id"], i["status"]) for i in body["items"]] == [(c, "failed"), (b, "waiting"), (a, "done")]
    assert body["total"] == 3
    assert [i["node_count"] for i in body["items"]] == [2, 3, 3]
    assert body["items"][0]["name"] == "alpha-c"
    assert "ts_delta(close, 5)" in body["items"][0]["note"]
    assert "macro" in body["items"][1]["note"]


@pytest.mark.asyncio
async def test_alphas_not_run_counts_as_pending(api, conn, night):
    await _seed_node(conn, _id_of(EXPR_A, "call:", "rank"), "not_run", batch_no=1)
    items = (await api.get(f"/api/v1/pool-dag/nights/{D}/alphas")).json()["items"]
    assert {i["name"]: i["status"] for i in items}["alpha-a"] == "pending"


@pytest.mark.asyncio
async def test_alphas_search_by_name_and_id(api, night):
    by_name = (await api.get(f"/api/v1/pool-dag/nights/{D}/alphas", params={"q": "ALPHA-B"})).json()
    assert [i["alpha_id"] for i in by_name["items"]] == [night[1]]
    by_id = (await api.get(f"/api/v1/pool-dag/nights/{D}/alphas", params={"q": str(night[2])})).json()
    assert [i["alpha_id"] for i in by_id["items"]] == [night[2]]
    assert by_id["total"] == 1


@pytest.mark.asyncio
async def test_alphas_status_filter(api, conn, night):
    await _seed_node(conn, _id_of(EXPR_C, "call:", "ts_delta"), "failed", batch_no=1)
    body = (await api.get(f"/api/v1/pool-dag/nights/{D}/alphas", params={"status": "failed"})).json()
    assert [i["alpha_id"] for i in body["items"]] == [night[2]]


@pytest.mark.asyncio
async def test_alphas_paginate(api, night):
    page = (await api.get(f"/api/v1/pool-dag/nights/{D}/alphas", params={"offset": 1, "limit": 1})).json()
    assert page["total"] == 3
    assert [i["alpha_id"] for i in page["items"]] == [night[1]]


@pytest.mark.asyncio
async def test_alphas_limit_computes_note_only_for_page(api, night, monkeypatch):
    calls = []
    real_note = pool_dag_service._alpha_note

    def counted_note(night_dag, states, aid, status):
        calls.append(aid)
        return real_note(night_dag, states, aid, status)

    monkeypatch.setattr(pool_dag_service, "_alpha_note", counted_note)
    resp = await api.get(f"/api/v1/pool-dag/nights/{D}/alphas", params={"limit": 2})
    assert resp.status_code == 200
    assert len(resp.json()["items"]) == 2
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_alphas_note_picks_first_topological_failed_node(api, conn, night):
    mean = _id_of(EXPR_A, "call:", "ts_mean")
    rank = _id_of(EXPR_A, "call:", "rank")
    await _seed_node(conn, rank, "failed", batch_no=1, error="rank error")
    await _seed_node(conn, mean, "failed", batch_no=1, error="mean error")

    resp = await api.get(f"/api/v1/pool-dag/nights/{D}/alphas", params={"q": "alpha-a"})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["note"] == "failed at ts_mean(close, 5)"


@pytest.mark.asyncio
async def test_graph_single_alpha_ancestors_only(api, night):
    body = (await api.get(f"/api/v1/pool-dag/nights/{D}/graph", params={"alpha_ids": str(night[0])})).json()

    close = _id_of(EXPR_A, "field:", "close")
    mean = _id_of(EXPR_A, "call:", "ts_mean")
    rank = _id_of(EXPR_A, "call:", "rank")
    nodes = {n["id"]: n for n in body["nodes"]}
    assert set(nodes) == {close, mean, rank}
    assert nodes[close]["kind"] == "field" and nodes[close]["label"] == "close"
    assert nodes[mean]["kind"] == "operator" and nodes[mean]["label"] == "ts_mean(close, 5)"
    assert nodes[rank]["kind"] == "output" and nodes[rank]["output_of"] == night[0]
    assert sorted(body["edges"]) == sorted([[close, mean], [mean, rank]])


@pytest.mark.asyncio
async def test_graph_two_alphas_union_and_shared_count(api, night):
    body = (await api.get(f"/api/v1/pool-dag/nights/{D}/graph", params={"alpha_ids": f"{night[0]},{night[2]}"})).json()
    nodes = {n["id"]: n for n in body["nodes"]}
    assert len(nodes) == 4
    assert nodes[_id_of(EXPR_A, "field:", "close")]["shared_count"] == 3
    assert nodes[_id_of(EXPR_A, "call:", "ts_mean")]["shared_count"] == 2
    assert nodes[_id_of(EXPR_C, "call:", "ts_delta")]["shared_count"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["", "abc"])
async def test_graph_rejects_bad_ids_422(api, night, value):
    assert (await api.get(f"/api/v1/pool-dag/nights/{D}/graph", params={"alpha_ids": value})).status_code == 422


@pytest.mark.asyncio
async def test_graph_rejects_5_alphas_422(api, night):
    ids = ",".join(str(night[0] + i) for i in range(5))
    assert (await api.get(f"/api/v1/pool-dag/nights/{D}/graph", params={"alpha_ids": ids})).status_code == 422


@pytest.mark.asyncio
async def test_graph_rejects_alpha_outside_night_422(api, night):
    resp = await api.get(f"/api/v1/pool-dag/nights/{D}/graph", params={"alpha_ids": "999999999"})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_node_without_state_is_pending(api, night):
    graph = (await api.get(f"/api/v1/pool-dag/nights/{D}/graph", params={"alpha_ids": str(night[0])})).json()
    assert {n["state"] for n in graph["nodes"]} == {"pending"}
    detail = (await api.get(f"/api/v1/pool-dag/nights/{D}/nodes/{_id_of(EXPR_A, 'call:', 'rank')}")).json()
    assert detail["state"] == "pending"
    assert detail["run_no"] is None and detail["error"] is None and detail["waiting_on"] == {}


@pytest.mark.asyncio
async def test_old_night_includes_retired_alpha(api, conn, night):
    await conn.execute(
        "UPDATE pool.member SET left_on = (now() AT TIME ZONE 'America/New_York')::date WHERE alpha_id = $1",
        night[1],
    )
    items = (await api.get(f"/api/v1/pool-dag/nights/{D}/alphas")).json()["items"]
    assert night[1] in [i["alpha_id"] for i in items]
    graph = (await api.get(f"/api/v1/pool-dag/nights/{D}/graph", params={"alpha_ids": str(night[1])})).json()
    assert _id_of(EXPR_B, "binary:") in {n["id"] for n in graph["nodes"]}


@pytest.mark.asyncio
async def test_alpha_without_artifact_stays_listed(api, conn, night):
    await conn.execute("UPDATE research.alpha SET expression = '' WHERE id = $1", night[2])
    items = (await api.get(f"/api/v1/pool-dag/nights/{D}/alphas")).json()["items"]
    gone = next(i for i in items if i["alpha_id"] == night[2])
    assert gone["node_count"] == 0 and gone["status"] == "pending"


@pytest.mark.asyncio
async def test_node_detail_error_and_waiting_on(api, conn, night):
    rank = _id_of(EXPR_A, "call:", "rank")
    mean = _id_of(EXPR_A, "call:", "ts_mean")
    waiting_on = {"families": {"macro": None}, "fields": ["fed_funds_rate"]}
    await _seed_node(conn, rank, "failed", batch_no=3, error="ZeroDivisionError: chia 0")
    await _seed_node(conn, mean, "waiting", waiting_on=waiting_on)

    failed = (await api.get(f"/api/v1/pool-dag/nights/{D}/nodes/{rank}")).json()
    assert failed["state"] == "failed" and failed["error"] == "ZeroDivisionError: chia 0"
    assert (failed["run_no"], failed["batch_no"]) == (2, 3)
    assert failed["stopped_by"] is None
    assert failed["parent_ids"] == [mean] and failed["child_ids"] == []

    waiting = (await api.get(f"/api/v1/pool-dag/nights/{D}/nodes/{mean}")).json()
    assert waiting["waiting_on"] == waiting_on
    assert waiting["shared_count"] == 2 and waiting["alphas_total"] == 2
    assert sorted(a["alpha_id"] for a in waiting["alphas"]) == sorted(night[:2])
    assert set(waiting["child_ids"]) == {rank, _id_of(EXPR_B, "binary:")}


@pytest.mark.asyncio
async def test_node_detail_alphas_paginate(api, night):
    close = _id_of(EXPR_A, "field:", "close")
    body = (await api.get(f"/api/v1/pool-dag/nights/{D}/nodes/{close}", params={"offset": 2, "limit": 5})).json()
    assert body["alphas_total"] == 3
    assert [a["alpha_id"] for a in body["alphas"]] == [night[2]]


@pytest.mark.asyncio
async def test_node_detail_not_run_has_stopped_by(api, conn, night):
    failed = _id_of(EXPR_A, "call:", "rank")
    other = _id_of(EXPR_B, "binary:")
    await _seed_node(conn, failed, "failed", batch_no=3, error="x")
    await _seed_node(conn, other, "not_run", batch_no=3)
    await _seed_batch(conn, 3, "failed", error="lỗi lô", alpha_ids=night)

    body = (await api.get(f"/api/v1/pool-dag/nights/{D}/nodes/{other}")).json()

    assert body["stopped_by"]["batch_no"] == 3
    assert body["stopped_by"]["failed_node_id"] == failed
    assert body["stopped_by"]["error"] == "lỗi lô"


@pytest.mark.asyncio
async def test_node_detail_unknown_404(api, night):
    assert (await api.get(f"/api/v1/pool-dag/nights/{D}/nodes/node_khong_co")).status_code == 404


@pytest.mark.asyncio
async def test_full_graph(api, night):
    body = (await api.get(f"/api/v1/pool-dag/nights/{D}/full-graph")).json()
    assert len(body["nodes"]) == 5
    assert {n["output_of"] for n in body["nodes"] if n["kind"] == "output"} == set(night)


@pytest.mark.asyncio
async def test_full_graph_409_over_150(api, conn):
    expr = " + ".join(f"ts_delta(close, {i})" for i in range(1, 80))
    await _seed_night(conn, [await _seed_alpha(conn, "big", expr)])
    assert (await api.get(f"/api/v1/pool-dag/nights/{D}/full-graph")).status_code == 409


@pytest.mark.asyncio
async def test_dag_is_cached_per_alpha_set(api, conn, night, monkeypatch):
    await api.get(f"/api/v1/pool-dag/nights/{D}/alphas")

    async def explode(*_a, **_k):
        raise AssertionError("không được đọc lại artifact")

    monkeypatch.setattr(pool_dag_service.repo, "load_alpha_rows", explode)
    assert (await api.get(f"/api/v1/pool-dag/nights/{D}/alphas")).status_code == 200


def test_node_label_examples():
    art = _dag("rank(ts_delta(close, 5))")["dag"]
    by_id = {n["id"]: n for n in art["nodes"]}
    delta = next(n for n in art["nodes"] if n.get("ref") == "ts_delta")
    rank = next(n for n in art["nodes"] if n.get("ref") == "rank")
    assert node_label(delta, by_id) == "ts_delta(close, 5)"
    assert node_label(rank, by_id) == "rank(ts_delta(close, 5))"

    long_art = _dag("rank(ts_mean(ts_delta(close, 5), 20))")["dag"]
    by_id = {n["id"]: n for n in long_art["nodes"]}
    rank = next(n for n in long_art["nodes"] if n.get("ref") == "rank")
    assert node_label(rank, by_id) == "rank(x)"

    two = _dag("ts_mean(ts_delta(close, 5), 20) - ts_mean(ts_delta(open, 5), 20)")["dag"]
    by_id = {n["id"]: n for n in two["nodes"]}
    minus = next(n for n in two["nodes"] if n.get("kind") == "binary")
    assert node_label(minus, by_id) == "a - b"
    unary = _dag("-close")["dag"]
    by_id = {n["id"]: n for n in unary["nodes"]}
    neg = next(n for n in unary["nodes"] if n.get("kind") == "unary")
    assert node_label(neg, by_id) == "-close"
    assert json.dumps(node_label(neg, by_id, output_of=7), ensure_ascii=False) == '"output #7"'
