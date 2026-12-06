from __future__ import annotations

import polars as pl
import pytest

from alpha_dsl import DAG, compile_alpha, merge_dags
from alpha_engine import asof_evaluator
from alpha_engine.asof_evaluator import evaluate_dag_asof_partial, prune_dag
from app.pool.frame import _merge_basis

from test_asof_evaluator import CATALOG, ENGINE


def test_prune_keeps_only_ancestors():
    art0 = compile_alpha("rank(close)", "a0", field_catalog=CATALOG).to_dict()
    art1 = compile_alpha("ts_mean(volume, 5)", "a1", field_catalog=CATALOG).to_dict()
    merged = merge_dags({"a0": DAG.from_dict(art0["dag"]), "a1": DAG.from_dict(art1["dag"])})
    dag = merged.to_dict()

    out_a0 = dag["outputs"]["a0.final"]
    out_a1 = dag["outputs"]["a1.final"]

    pruned = prune_dag(dag, targets={out_a0})

    pruned_node_ids = {n["id"] for n in pruned["nodes"]}
    assert out_a0 in pruned_node_ids
    assert out_a1 not in pruned_node_ids

    volume_nodes = [n["id"] for n in art1["dag"]["nodes"] if n.get("ref") == "volume"]
    assert len(volume_nodes) > 0
    for vn in volume_nodes:
        assert vn not in pruned_node_ids

    for n in art1["dag"]["nodes"]:
        assert n["id"] not in pruned_node_ids

    assert pruned.get("outputs") == {"a0.final": out_a0}

    expected_order = [n["id"] for n in dag["nodes"] if n["id"] in pruned_node_ids]
    actual_order = [n["id"] for n in pruned["nodes"]]
    assert actual_order == expected_order


def test_prune_stops_at_precomputed():
    art = compile_alpha("rank(ts_mean(close, 5))", "a0", field_catalog=CATALOG).to_dict()
    dag = art["dag"]

    ts_mean_nodes = [n["id"] for n in dag["nodes"] if n.get("ref") == "ts_mean"]
    assert len(ts_mean_nodes) == 1
    ts_mean_id = ts_mean_nodes[0]

    close_nodes = [n["id"] for n in dag["nodes"] if n.get("ref") == "close"]
    assert len(close_nodes) == 1
    close_id = close_nodes[0]

    out_id = dag["outputs"]["a0.final"]

    pruned = prune_dag(dag, targets={out_id}, precomputed={ts_mean_id})
    pruned_node_ids = {n["id"] for n in pruned["nodes"]}

    assert ts_mean_id in pruned_node_ids
    assert close_id not in pruned_node_ids
    assert out_id in pruned_node_ids

    by_id = {n["id"]: n for n in dag["nodes"]}
    for child_id in by_id[ts_mean_id].get("children", []):
        assert child_id not in pruned_node_ids


def test_partial_skips_unneeded_nodes_same_result():
    expr0 = "rank(close)"
    expr1 = "ts_mean(volume, 5)"
    art0 = compile_alpha(expr0, "a0", field_catalog=CATALOG).to_dict()
    art1 = compile_alpha(expr1, "a1", field_catalog=CATALOG).to_dict()
    merged = merge_dags({"a0": DAG.from_dict(art0["dag"]), "a1": DAG.from_dict(art1["dag"])})
    basis = _merge_basis({"a0": art0, "a1": art1})
    dag = merged.to_dict()

    out_a0 = dag["outputs"]["a0.final"]

    full_df, _ = evaluate_dag_asof_partial(dag, ENGINE, basis)

    dag_subset = {**dag, "outputs": {"a0.final": out_a0}}
    partial_df, kept = evaluate_dag_asof_partial(dag_subset, ENGINE, basis, keep=[])
    assert kept == {}

    full_sorted = full_df.sort(["date", "security_id"])
    partial_sorted = partial_df.sort(["date", "security_id"])
    assert partial_sorted[out_a0].equals(full_sorted[out_a0], null_equal=True)

    for n in art1["dag"]["nodes"]:
        assert n["id"] not in partial_df.columns


def test_prune_with_stacked_node(monkeypatch: pytest.MonkeyPatch) -> None:
    expr0 = "ts_sum(close > 5, 3)"
    expr1 = "rank(volume)"
    art0 = compile_alpha(expr0, "a0", field_catalog=CATALOG).to_dict()
    art1 = compile_alpha(expr1, "a1", field_catalog=CATALOG).to_dict()
    merged = merge_dags({"a0": DAG.from_dict(art0["dag"]), "a1": DAG.from_dict(art1["dag"])})
    basis = _merge_basis({"a0": art0, "a1": art1})
    dag = merged.to_dict()

    out_a0 = dag["outputs"]["a0.final"]

    calls: list[str] = []
    real_stacked_node = asof_evaluator._stacked_node

    def spy_stacked_node(node, *args, **kwargs):
        calls.append(node["id"])
        return real_stacked_node(node, *args, **kwargs)

    monkeypatch.setattr(asof_evaluator, "_stacked_node", spy_stacked_node)

    single_df, _ = evaluate_dag_asof_partial(art0["dag"], ENGINE, art0["basis"])
    assert len(calls) >= 1
    calls.clear()

    dag_subset = {**dag, "outputs": {"a0.final": out_a0}}
    partial_df, _ = evaluate_dag_asof_partial(dag_subset, ENGINE, basis)

    assert len(calls) >= 1

    single_sorted = single_df.sort(["date", "security_id"])
    partial_sorted = partial_df.sort(["date", "security_id"])
    assert partial_sorted[out_a0].equals(single_sorted[out_a0], null_equal=True)

    for n in art1["dag"]["nodes"]:
        assert n["id"] not in partial_df.columns

