from __future__ import annotations

import polars as pl
import pytest

from alpha_dsl import compile_alpha
from alpha_engine import asof_evaluator
from alpha_engine.asof_evaluator import (
    evaluate_dag_asof_partial,
    live_peak,
    release_schedule,
)

from test_asof_evaluator import CATALOG, ENGINE


def test_release_schedule_chain():
    expr = "rank(ts_mean(abs(close - open), 5))"
    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]
    sched = release_schedule(dag, basis)

    ts_mean_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "ts_mean")
    abs_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "abs")

    assert abs_id in sched[ts_mean_id]
    peak = live_peak(dag, basis)
    assert peak == 2


def test_release_schedule_wide():
    expr = " + ".join(f"ts_mean(close, {w})" for w in range(2, 8))
    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]

    peak = live_peak(dag, basis)
    assert 2 <= peak <= 7


def test_release_frame_width_at_stacked_nodes(monkeypatch):
    expr = "ts_sum(close > 5, 3) + ts_sum(volume > 1000, 3) + rank(close - open)"
    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]

    peak = live_peak(dag, basis)
    input_cols = len(ENGINE.columns)

    observed_widths = []
    orig_stacked = asof_evaluator._stacked_node

    def _recording_stacked(node, entry, frame, by_id, b, cache, max_stack, chunk):
        observed_widths.append(frame.width)
        return orig_stacked(node, entry, frame, by_id, b, cache, max_stack, chunk)

    monkeypatch.setattr(asof_evaluator, "_stacked_node", _recording_stacked)
    evaluate_dag_asof_partial(dag, ENGINE, basis, release=True)

    assert len(observed_widths) == 2
    for w in observed_widths:
        assert w <= input_cols + peak


def test_release_keeps_outputs_and_keep_columns():
    expr = "rank(ts_mean(abs(close - open), 5))"
    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]

    out_id = dag["outputs"]["a0.final"]
    diff_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "-")
    ts_mean_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "ts_mean")
    abs_id = next(n["id"] for n in dag["nodes"] if n.get("ref") == "abs")

    res_rel, kept_rel = evaluate_dag_asof_partial(dag, ENGINE, basis, keep=[diff_id], release=True)
    assert out_id in res_rel.columns
    assert diff_id in res_rel.columns
    assert diff_id in kept_rel
    assert abs_id not in res_rel.columns
    assert ts_mean_id not in res_rel.columns

    res_def, kept_def = evaluate_dag_asof_partial(dag, ENGINE, basis, keep=[diff_id])
    assert out_id in res_def.columns
    assert diff_id in res_def.columns
    assert abs_id in res_def.columns
    assert ts_mean_id in res_def.columns

    assert res_rel[out_id].equals(res_def[out_id], null_equal=True)
    assert kept_rel[diff_id].equals(kept_def[diff_id], null_equal=True)


@pytest.mark.parametrize("expr", [
    "ts_mean(rank(pasteurize(close)), 4)",
    "ts_mean(trade_when(close > 5, close, -1) + close, 3)",
])
def test_release_keeps_stacked_block_leaves(expr: str):
    frame = ENGINE
    if "in_universe" not in frame.columns:
        frame = frame.with_columns(pl.lit(True).alias("in_universe"))

    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]
    out_id = dag["outputs"]["a0.final"]

    res_rel, _ = evaluate_dag_asof_partial(dag, frame, basis, release=True)
    res_def, _ = evaluate_dag_asof_partial(dag, frame, basis, release=False)

    assert res_rel[out_id].equals(res_def[out_id], null_equal=True)


@pytest.mark.parametrize("expr", [
    "ts_mean(ts_mean(close, 3) > 5, 5)",
    "close / net_income",
    "close * fed_funds_rate",
    "close / vwap",
])
def test_release_byte_identical(expr: str):
    frame = ENGINE
    if "net_income" not in frame.columns:
        frame = frame.with_columns(pl.lit(500000.0).alias("net_income"))
    if "fed_funds_rate" not in frame.columns:
        frame = frame.with_columns(pl.lit(5.25).alias("fed_funds_rate"))

    art = compile_alpha(expr, "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]
    basis = art["basis"]
    out_id = dag["outputs"]["a0.final"]

    res_rel, _ = evaluate_dag_asof_partial(dag, frame, basis, release=True)
    res_def, _ = evaluate_dag_asof_partial(dag, frame, basis, release=False)

    assert res_rel[out_id].equals(res_def[out_id], null_equal=True)
