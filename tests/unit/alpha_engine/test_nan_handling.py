import datetime as dt
import polars as pl
import pytest
from alpha_engine.nan_handling import current_mode, nan_handling_scope
from alpha_engine.polars_evaluator import evaluate_artifact, evaluate_dag

DAYS = [dt.date(2024, 1, d) for d in range(2, 8)]


def _frame():
    rows = [{"date": d, "security_id": "A", "x": None} for d in DAYS]
    rows += [{"date": d, "security_id": "B", "x": (5.0 if i == 1 else None)} for i, d in enumerate(DAYS)]
    return pl.DataFrame(rows, schema={"date": pl.Date, "security_id": pl.Utf8, "x": pl.Float64})


DAG_TS_MEAN = {
    "nodes": [
        {"id": "x", "kind": "field", "ref": "x"},
        {"id": "w", "kind": "literal", "value": 3},
        {"id": "m", "kind": "call", "ref": "ts_mean", "children": ["x", "w"]},
    ],
    "outputs": {"alpha": "m"},
}


def _run_ts(mode):
    with nan_handling_scope(mode):
        return evaluate_dag(DAG_TS_MEAN, _frame()).sort(["security_id", "date"])["m"].to_list()


def test_ts_mean_on_identical_to_off():
    res_off = _run_ts("off")
    res_on = _run_ts("on")
    assert res_off == res_on
    assert res_off[:6] == [None] * 6
    assert res_off[6:] == [None, None, 5.0, 5.0, None, None]


def test_ts_delay_on_identical_to_off():
    dag_delay = {
        "nodes": [
            {"id": "x", "kind": "field", "ref": "x"},
            {"id": "d", "kind": "literal", "value": 2},
            {"id": "out", "kind": "call", "ref": "ts_delay", "children": ["x", "d"]},
        ],
        "outputs": {"alpha": "out"},
    }
    with nan_handling_scope("off"):
        res_off = evaluate_dag(dag_delay, _frame()).sort(["security_id", "date"])["out"].to_list()
    with nan_handling_scope("on"):
        res_on = evaluate_dag(dag_delay, _frame()).sort(["security_id", "date"])["out"].to_list()

    assert res_off == res_on
    assert res_off[:6] == [None] * 6
    assert res_off[6:] == [None, None, None, 5.0, None, None]


def test_ts_corr_on_identical_to_off():
    dates = [dt.date(2024, 1, d) for d in range(1, 7)]
    df = pl.DataFrame({
        "date": dates,
        "security_id": ["A"] * 6,
        "x": [None, None, None, None, None, None],
        "y": [None, None, None, None, None, None],
    })
    dag_corr = {
        "nodes": [
            {"id": "x", "kind": "field", "ref": "x"},
            {"id": "y", "kind": "field", "ref": "y"},
            {"id": "w", "kind": "literal", "value": 3},
            {"id": "c", "kind": "call", "ref": "ts_corr", "children": ["x", "y", "w"]},
        ],
        "outputs": {"alpha": "c"},
    }
    with nan_handling_scope("off"):
        out_off = evaluate_dag(dag_corr, df).sort(["security_id", "date"])["c"].to_list()
    with nan_handling_scope("on"):
        out_on = evaluate_dag(dag_corr, df).sort(["security_id", "date"])["c"].to_list()

    assert out_off == [None] * 6
    assert out_on == out_off


def test_group_mean_nan_handling_off_vs_on():
    d = dt.date(2024, 1, 2)
    df = pl.DataFrame({
        "date": [d] * 4,
        "security_id": ["A", "B", "C", "D"],
        "x": [10.0, 15.0, None, float("nan")],
        "w": [1.0, 1.0, 1.0, 1.0],
        "g": ["Tech", "Tech", "Tech", "Tech"],
    })
    dag_gm = {
        "nodes": [
            {"id": "x", "kind": "field", "ref": "x"},
            {"id": "w", "kind": "field", "ref": "w"},
            {"id": "g", "kind": "field", "ref": "g", "value_type": "GROUP_FIELD"},
            {"id": "gm", "kind": "call", "ref": "group_mean", "children": ["x", "w", "g"]},
        ],
        "outputs": {"alpha": "gm"},
    }

    with nan_handling_scope("off"):
        out_off = evaluate_dag(dag_gm, df).sort("security_id")["gm"].to_list()
    assert out_off[:2] == pytest.approx([12.0, 12.0], abs=1e-9)
    assert out_off[2] is None
    assert out_off[3] is None

    with nan_handling_scope("on"):
        out_on = evaluate_dag(dag_gm, df).sort("security_id")["gm"].to_list()
    assert out_on == pytest.approx([12.0, 12.0, 12.0, 12.0], abs=1e-9)


def test_evaluate_artifact_group_mean_nan_handling():
    from pathlib import Path
    from alpha_dsl import compile_alpha, load_catalog_dir
    from alpha_engine.basis import BASIS_PRICE_COL, BASIS_SPLIT_COL

    cat = load_catalog_dir(Path("configs/fields"))
    art = compile_alpha("group_mean(close, 1, sector)", field_catalog=cat).to_dict()
    d = dt.date(2024, 1, 2)
    df = pl.DataFrame({
        "date": [d] * 3,
        "security_id": ["A", "B", "C"],
        "close": [10.0, 15.0, None],
        "sector": ["Tech", "Tech", "Tech"],
        BASIS_PRICE_COL: [1.0] * 3,
        BASIS_SPLIT_COL: [1.0] * 3,
    })
    out_id = art["dag"]["outputs"]["alpha.final"]

    out_off = evaluate_artifact(art, df, nan_handling="off").sort("security_id")[out_id].to_list()
    assert out_off[:2] == pytest.approx([12.0, 12.0], abs=1e-9)
    assert out_off[2] is None

    out_on = evaluate_artifact(art, df, nan_handling="on").sort("security_id")[out_id].to_list()
    assert out_on == pytest.approx([12.0, 12.0, 12.0], abs=1e-9)
