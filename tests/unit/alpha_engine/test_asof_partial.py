from __future__ import annotations

from pathlib import Path
import polars as pl
import pytest

from alpha_dsl import DAG, compile_alpha, load_catalog_dir, merge_dags
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.asof_evaluator import cut_safe, evaluate_dag_asof, evaluate_dag_asof_partial, node_classes
from alpha_engine.basis import to_seen
from app.pool.frame import _merge_basis

from test_asof_evaluator import ENGINE, _compile, _out_id, CATALOG


def test_node_classes():
    art = _compile("ts_mean(close > 5, 5)")
    dag, basis = art["dag"], art["basis"]
    classes = node_classes(dag, basis)

    by_id = {n["id"]: n for n in dag["nodes"]}
    for nid, cls_name in classes.items():
        assert cls_name in ("INV", "HOM", "GEN")
        assert cls_name == basis[nid]["cls"]
        node = by_id[nid]
        if node.get("kind") == "field" and node.get("ref") == "close":
            assert cls_name == "HOM"
        elif node.get("kind") == "literal":
            assert cls_name == "INV"
        elif node.get("ref") == ">":
            assert cls_name == "GEN"
        elif node.get("ref") == "ts_mean":
            assert cls_name == "GEN"


def test_gen_inside_stack_not_cut_safe():
    exprs = [
        "ts_mean(close > 5, 5)",
        "ts_mean(rank(close > 5), 5)",
        "ts_mean(ts_mean(close, 3) > 5, 5)",
        "ts_delta(ts_mean(close, 3), 2)",
    ]
    arts = {f"a{i}": compile_alpha(e, f"a{i}", field_catalog=CATALOG).to_dict() for i, e in enumerate(exprs)}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    basis = _merge_basis(arts)
    dag = merged.to_dict()

    safe = cut_safe(dag, basis)
    by_id = {n["id"]: n for n in dag["nodes"]}

    for n in dag["nodes"]:
        nid = n["id"]
        if n.get("kind") == "field":
            assert nid not in safe, f"Field node '{n.get('ref')}' must not be cut_safe"

        if n.get("ref") == ">":
            assert nid not in safe, f"GEN comparison node '{nid}' inside stack must not be cut_safe"
        if n.get("ref") == "rank" and any(by_id[c].get("ref") == ">" for c in n.get("children", [])):
            assert nid not in safe, f"GEN rank node '{nid}' inside stack must not be cut_safe"

        if n.get("ref") == "ts_mean" and any(by_id[c].get("ref") == "close" for c in n.get("children", [])):
            if basis[nid]["cls"] == "HOM":
                assert nid in safe, f"HOM leaf node '{nid}' must be cut_safe"

    out_id_a0 = merged.outputs["a0.final"]
    assert out_id_a0 in safe, "Root stacked node read outside stack block must be cut_safe"


def test_hom_cache_is_hat_repr():
    art = _compile("ts_mean(close, 5)")
    dag, basis = art["dag"], art["basis"]
    out_id = _out_id(art)

    df, kept = evaluate_dag_asof_partial(dag, ENGINE, basis, keep=[out_id])

    assert out_id in kept
    cached_series = kept[out_id]
    seen_in_df = df[out_id]

    entry = basis[out_id]
    p, q = entry["p"], entry["q"]
    assert p == 1 and q == 0

    diff_mask = cached_series != seen_in_df
    assert diff_mask.sum() > 0, "HOM cache at base basis must differ from seen output on days with factors"

    g = df[BASIS_PRICE_COL]
    gs = df[BASIS_SPLIT_COL]
    converted_back = cached_series * (g ** (-p)) * (gs ** (-q))

    diff = (converted_back - seen_in_df).drop_nulls().abs().max()
    assert diff < 1e-9


def test_partial_equals_full():
    exprs = [
        "ts_mean(ts_delta(close, 3), 5)",
        "rank(close > 5)",
        "ts_corr(vwap, volume, 10)",
        "ts_mean(rank(close > 5), 5)",
        "ts_mean(ts_mean(close, 3) > 5, 5)",
        "ts_delta(ts_mean(close, 3), 2)",
        "ts_decay_linear(ts_mean(close, 3), 4)",
        "ts_mean(ts_decay_linear(close, 5), 3)",
    ]
    arts = {f"a{i}": compile_alpha(e, f"a{i}", field_catalog=CATALOG).to_dict() for i, e in enumerate(exprs)}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    basis = _merge_basis(arts)
    dag = merged.to_dict()

    full_df = evaluate_dag_asof(dag, ENGINE, basis)

    safe_nodes = cut_safe(dag, basis)
    outputs = set(dag.get("outputs", {}).values())
    intermediate_keep = [nid for nid in safe_nodes if nid not in outputs]

    pass1_df, kept = evaluate_dag_asof_partial(dag, ENGINE, basis, keep=intermediate_keep)

    assert len(kept) > 0
    assert set(kept.keys()) == set(intermediate_keep)
    assert all(nid not in outputs for nid in kept.keys())

    pass2_df, _ = evaluate_dag_asof_partial(dag, ENGINE, basis, precomputed=kept)

    full_sorted = full_df.sort(["date", "security_id"])
    pass2_sorted = pass2_df.sort(["date", "security_id"])
    assert pass2_sorted.equals(full_sorted, null_equal=True)


def test_evaluate_dag_asof_return_signatures():
    art = _compile("close > 5")
    dag, basis = art["dag"], art["basis"]

    df = evaluate_dag_asof(dag, ENGINE, basis)
    assert isinstance(df, pl.DataFrame)

    res = evaluate_dag_asof_partial(dag, ENGINE, basis)
    assert isinstance(res, tuple)
    assert len(res) == 2
    res_df, res_kept = res
    assert isinstance(res_df, pl.DataFrame)
    assert res_kept == {}

    res_empty_keep = evaluate_dag_asof_partial(dag, ENGINE, basis, keep=[])
    assert isinstance(res_empty_keep, tuple)
    assert res_empty_keep[1] == {}


def test_invalid_cut_safe_raises_value_error():
    art = _compile("close > 5")
    dag, basis = art["dag"], art["basis"]

    close_nid = [n["id"] for n in dag["nodes"] if n.get("ref") == "close"][0]
    safe = cut_safe(dag, basis)
    assert close_nid not in safe

    with pytest.raises(ValueError, match="không thuộc cut_safe"):
        evaluate_dag_asof_partial(dag, ENGINE, basis, keep=[close_nid])

    dummy_series = ENGINE["close"]
    with pytest.raises(ValueError, match="không thuộc cut_safe"):
        evaluate_dag_asof_partial(dag, ENGINE, basis, precomputed={close_nid: dummy_series})
