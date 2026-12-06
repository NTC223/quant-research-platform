from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from alpha_dsl import DAG, compile_alpha, load_catalog_dir, merge_dags
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine import asof_evaluator
from alpha_engine.asof_evaluator import (
    evaluate_dag_asof_partial,
    tail_rows_needed,
)
from app.pool.frame import _merge_basis

ROOT = Path(__file__).resolve().parents[3]
CATALOG = load_catalog_dir(ROOT / "configs" / "fields")


def test_tail_rows_chain():
    expr = "ts_mean(ts_arg_max(close + returns, 5), 3)"
    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]
    out_id = dag["outputs"]["a0.final"]

    k = tail_rows_needed(dag, basis, {out_id: 1}, total_rows=40)

    by_id = {n["id"]: n for n in dag["nodes"]}
    ts_arg_max_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "ts_arg_max")
    plus_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "+")
    close_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "close")
    returns_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "returns")

    assert k[out_id] == 1
    assert k[ts_arg_max_id] == 4
    assert k[plus_id] == 9
    assert k[close_id] == 9
    assert k[returns_id] == 9


def test_tail_rows_union_over_parents():
    arts = {
        "a": compile_alpha("ts_sum(close > 5, 4)", "a", field_catalog=CATALOG).to_dict(),
        "b": compile_alpha("ts_mean(ts_sum(close > 5, 4), 10)", "b", field_catalog=CATALOG).to_dict(),
    }
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    basis = _merge_basis(arts)
    dag = merged.to_dict()

    out_a = dag["outputs"]["a.final"]
    out_b = dag["outputs"]["b.final"]

    k = tail_rows_needed(dag, basis, {out_a: 1, out_b: 1}, total_rows=40)

    assert k[out_a] == 11


def test_tail_rows_full_for_stateful_and_unknown_window():
    art1 = compile_alpha("days_from_last_change(close > 5)", "a1", field_catalog=CATALOG).to_dict()
    dag1 = art1["dag"]
    basis1 = art1["basis"]
    out1 = dag1["outputs"]["a1.final"]
    cmp1 = next(n["id"] for n in dag1["nodes"] if n.get("ref") == ">")
    k1 = tail_rows_needed(dag1, basis1, {out1: 1}, total_rows=40)
    assert k1[cmp1] == 40

    art2 = compile_alpha("ts_backfill(close > 5, 5, 2)", "a2", field_catalog=CATALOG).to_dict()
    dag2 = art2["dag"]
    basis2 = art2["basis"]
    out2 = dag2["outputs"]["a2.final"]
    cmp2 = next(n["id"] for n in dag2["nodes"] if n.get("ref") == ">")
    k2 = tail_rows_needed(dag2, basis2, {out2: 1}, total_rows=40)
    assert k2[cmp2] == 40

    art3 = compile_alpha("ts_mean(close > 5, 5)", "a3", field_catalog=CATALOG).to_dict()
    dag3 = art3["dag"]
    basis3 = dict(art3["basis"])
    out3 = dag3["outputs"]["a3.final"]
    cmp3 = next(n["id"] for n in dag3["nodes"] if n.get("ref") == ">")
    basis3[out3] = {**basis3[out3], "lb": 0}
    k3 = tail_rows_needed(dag3, basis3, {out3: 1}, total_rows=40)
    assert k3[cmp3] == 40


def _build_test_frame_40d() -> pl.DataFrame:
    n_days = 40
    d0 = date(2024, 1, 1)
    days = [d0 + timedelta(days=i) for i in range(n_days)]
    securities = ("A", "B", "C", "D", "E")

    rows = []
    for sec in securities:
        for i, d in enumerate(days):
            if sec == "A" and i >= 20:
                g, gs = 2.0, 2.0
            else:
                g, gs = 1.0, 1.0
            raw_close = 100.0 + i + (0.5 * (i % 3))
            c = raw_close / g
            ret = 0.01 * ((i % 5) - 2)
            rows.append({
                "date": d,
                "security_id": sec,
                "industry": "tech" if sec in ("A", "C", "E") else "fin",
                "open": c * 0.99,
                "high": c * 1.02,
                "low": c * 0.97,
                "close": c,
                "vwap": c * 1.001,
                "volume": 1000.0 + 10.0 * i,
                "returns": ret,
                "raw_close": raw_close,
                BASIS_PRICE_COL: g,
                BASIS_SPLIT_COL: gs,
            })

    schema = {
        "date": pl.Date,
        "security_id": pl.String,
        "industry": pl.String,
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "vwap": pl.Float64,
        "volume": pl.Float64,
        "returns": pl.Float64,
        "raw_close": pl.Float64,
        BASIS_PRICE_COL: pl.Float64,
        BASIS_SPLIT_COL: pl.Float64,
    }
    return pl.DataFrame(rows, schema=schema).sort(["security_id", "date"])


def test_stacked_tail_equals_full_on_tail():
    frame = _build_test_frame_40d()
    expr = "ts_arg_max(close + returns, 5)"
    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]
    out_id = dag["outputs"]["a0.final"]

    full_df, _ = evaluate_dag_asof_partial(dag, frame, basis)

    tail_df, _ = evaluate_dag_asof_partial(dag, frame, basis, stack_tail={out_id: 3})

    assert tail_df.height == frame.height

    for sec in ("A", "B", "C", "D", "E"):
        full_sec = full_df.filter(pl.col("security_id") == sec)
        tail_sec = tail_df.filter(pl.col("security_id") == sec)

        assert tail_sec.height == 40
        assert tail_sec.tail(3)[out_id].equals(full_sec.tail(3)[out_id], null_equal=True)
        assert tail_sec.head(37)[out_id].is_null().all()

    assert tail_df[out_id].null_count() == 185


def test_stacked_tail_builds_only_needed_days(monkeypatch):
    frame = _build_test_frame_40d()
    expr = "ts_arg_max(close + returns, 5)"
    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]
    out_id = dag["outputs"]["a0.final"]

    call_count = 0
    total_taus = 0
    orig_stack_index = asof_evaluator._stack_index

    def _counting_stack_index(taus, depth, n, days):
        nonlocal call_count, total_taus
        call_count += 1
        total_taus += len(taus)
        return orig_stack_index(taus, depth, n, days)

    monkeypatch.setattr(asof_evaluator, "_stack_index", _counting_stack_index)

    evaluate_dag_asof_partial(dag, frame, basis, stack_tail={out_id: 3})

    assert total_taus == 3, f"Expected total len(taus) == 3, got {total_taus} across {call_count} calls"


def test_stacked_tail_release_true_and_false():
    frame = _build_test_frame_40d()
    expr = "ts_arg_max(close + returns, 5)"
    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]
    out_id = dag["outputs"]["a0.final"]

    res_false, _ = evaluate_dag_asof_partial(dag, frame, basis, stack_tail={out_id: 3}, release=False)
    res_true, _ = evaluate_dag_asof_partial(dag, frame, basis, stack_tail={out_id: 3}, release=True)

    assert res_true[out_id].equals(res_false[out_id], null_equal=True)
    assert res_true[out_id].null_count() == 185


@pytest.mark.parametrize("base_op", ["ts_delay", "ts_delta", "last_diff_value"])
@pytest.mark.parametrize("wrapper_name", ["rank", "ts_sum"])
@pytest.mark.parametrize("tail", [1, 3])
def test_tail_equals_full_for_delay_ops(base_op: str, wrapper_name: str, tail: int):
    frame = _build_test_frame_40d()
    if wrapper_name == "rank":
        expr = f"rank({base_op}(close + returns, 5))"
        expected_leaf_k = tail + 5
    else:
        expr = f"ts_sum({base_op}(close + returns, 5), 3)"
        expected_leaf_k = tail + 3 + 5

    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]
    out_id = dag["outputs"]["a0.final"]
    leaf_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "close")

    full_df, _ = evaluate_dag_asof_partial(dag, frame, basis)

    tail_map = tail_rows_needed(dag, basis, {out_id: tail}, total_rows=40)
    assert tail_map[leaf_id] == expected_leaf_k

    tail_df, _ = evaluate_dag_asof_partial(dag, frame, basis, stack_tail=tail_map)

    for sec in ("A", "B", "C", "D", "E"):
        full_sec = full_df.filter(pl.col("security_id") == sec)
        tail_sec = tail_df.filter(pl.col("security_id") == sec)
        assert tail_sec.tail(tail)[out_id].equals(full_sec.tail(tail)[out_id], null_equal=True)

    if wrapper_name == "rank":
        sub_frame = frame.group_by("security_id", maintain_order=True).tail(tail_map[leaf_id])
        sub_res, _ = evaluate_dag_asof_partial(dag, sub_frame, basis)
        for sec in ("A", "B", "C", "D", "E"):
            full_sec = full_df.filter(pl.col("security_id") == sec)
            sub_sec = sub_res.filter(pl.col("security_id") == sec)
            assert sub_sec.tail(tail)[out_id].equals(full_sec.tail(tail)[out_id], null_equal=True)


def test_stacked_tail_warm_branch():
    d0 = date(2024, 1, 1)
    n_days = 12
    days = [d0 + timedelta(days=i) for i in range(n_days)]
    securities = ("A", "B", "C")
    rows = []
    for sec in securities:
        for i, d in enumerate(days):
            g = 2.0 if sec == "A" and i >= 6 else 1.0
            gs = 2.0 if sec == "A" and i >= 6 else 1.0
            c = (100.0 + i) / g
            rows.append({
                "date": d,
                "security_id": sec,
                "industry": "tech" if sec in ("A", "C") else "fin",
                "open": c * 0.99,
                "high": c * 1.02,
                "low": c * 0.97,
                "close": c,
                "vwap": c * 1.001,
                "volume": 1000.0 + 10.0 * i,
                "returns": 0.01 * ((i % 5) - 2),
                "raw_close": 100.0 + i,
                BASIS_PRICE_COL: g,
                BASIS_SPLIT_COL: gs,
            })
    schema = {
        "date": pl.Date,
        "security_id": pl.String,
        "industry": pl.String,
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "vwap": pl.Float64,
        "volume": pl.Float64,
        "returns": pl.Float64,
        "raw_close": pl.Float64,
        BASIS_PRICE_COL: pl.Float64,
        BASIS_SPLIT_COL: pl.Float64,
    }
    frame = pl.DataFrame(rows, schema=schema).sort(["security_id", "date"])

    expr = "ts_arg_max(close + returns, 5)"
    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]
    out_id = dag["outputs"]["a0.final"]

    full_df, _ = evaluate_dag_asof_partial(dag, frame, basis)

    tail_df, _ = evaluate_dag_asof_partial(dag, frame, basis, stack_tail={out_id: 10})

    assert tail_df.height == frame.height
    for sec in securities:
        full_sec = full_df.filter(pl.col("security_id") == sec)
        tail_sec = tail_df.filter(pl.col("security_id") == sec)
        assert tail_sec.height == n_days
        assert tail_sec.head(2)[out_id].is_null().all()
        assert tail_sec.tail(10)[out_id].equals(full_sec.tail(10)[out_id], null_equal=True)
