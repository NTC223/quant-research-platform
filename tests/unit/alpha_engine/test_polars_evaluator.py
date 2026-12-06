from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from alpha_engine.errors import EvaluationError, UnsupportedOperatorError
from alpha_engine.polars_evaluator import evaluate_artifact, evaluate_dag

D0 = date(2024, 1, 1)


def test_each_node_becomes_a_column_aliased_by_node_id() -> None:
    artifact = {
        "dag": {
            "nodes": [
                {"id": "n1", "kind": "field", "ref": "close"},
                {"id": "n2", "kind": "call", "ref": "rank", "children": ["n1"]},
            ],
            "outputs": {"alpha": "n2"},
        }
    }
    frame = pl.DataFrame({"date": [D0] * 3, "security_id": list("ABC"), "close": [1.0, 2.0, 3.0]})
    out = evaluate_dag(artifact["dag"], frame)
    assert "n2" in out.columns
    assert out["n2"].to_list() == pytest.approx([0.0, 0.5, 1.0])


def test_collects_exactly_once() -> None:
    import alpha_engine.polars_evaluator as mod

    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert src.count(".collect()") == 1


def test_missing_dag_raises() -> None:
    with pytest.raises(EvaluationError):
        evaluate_artifact({}, pl.DataFrame())


def test_all_node_kinds_evaluation() -> None:
    dag = {
        "nodes": [
            {"id": "lit1", "kind": "literal", "value": 2.0},
            {"id": "lit_int", "kind": "literal", "value": 2},
            {"id": "f_close", "kind": "field", "ref": "close"},
            {"id": "f_flag", "kind": "field", "ref": "flag"},
            {"id": "u_neg", "kind": "unary", "ref": "-", "children": ["f_close"]},
            {"id": "u_not", "kind": "unary", "ref": "not", "children": ["f_flag"]},
            {"id": "b_add", "kind": "binary", "ref": "+", "children": ["f_close", "lit1"]},
            {"id": "b_sub", "kind": "binary", "ref": "-", "children": ["f_close", "lit1"]},
            {"id": "b_mul", "kind": "binary", "ref": "*", "children": ["f_close", "lit1"]},
            {"id": "b_div", "kind": "binary", "ref": "/", "children": ["f_close", "lit1"]},
            {"id": "b_pow", "kind": "binary", "ref": "**", "children": ["f_close", "lit1"]},
            {"id": "b_gt", "kind": "binary", "ref": ">", "children": ["f_close", "lit1"]},
            {"id": "b_and", "kind": "binary", "ref": "and", "children": ["f_flag", "b_gt"]},
            {"id": "b_or", "kind": "binary", "ref": "or", "children": ["f_flag", "b_gt"]},
            {"id": "tern", "kind": "ternary", "ref": "?:", "children": ["f_flag", "f_close", "lit1"]},
            {"id": "c_ts_delay", "kind": "call", "ref": "ts_delay", "children": ["f_close", "lit_int"]},
        ],
        "outputs": {"final": "tern"},
    }
    frame = pl.DataFrame(
        {
            "date": [D0, D0, D0],
            "security_id": ["A", "B", "C"],
            "close": [1.0, 2.0, 3.0],
            "flag": [True, False, True],
        }
    )
    out = evaluate_dag(dag, frame)
    assert out["u_neg"].to_list() == [-1.0, -2.0, -3.0]
    assert out["u_not"].to_list() == [False, True, False]
    assert out["b_add"].to_list() == [3.0, 4.0, 5.0]
    assert out["b_sub"].to_list() == [-1.0, 0.0, 1.0]
    assert out["b_mul"].to_list() == [2.0, 4.0, 6.0]
    assert out["b_div"].to_list() == [0.5, 1.0, 1.5]
    assert out["b_pow"].to_list() == [1.0, 4.0, 9.0]
    assert out["b_gt"].to_list() == [False, False, True]
    assert out["b_and"].to_list() == [False, False, True]
    assert out["b_or"].to_list() == [True, False, True]
    assert out["tern"].to_list() == [1.0, 2.0, 3.0]


def test_invalid_node_and_structure_errors() -> None:
    frame = pl.DataFrame({"date": [D0], "security_id": ["A"], "close": [1.0]})

    with pytest.raises(EvaluationError, match="DAG must contain"):
        evaluate_dag({"nodes": "not_a_list", "outputs": {}}, frame)

    with pytest.raises(EvaluationError, match="missing ref"):
        evaluate_dag({"nodes": [{"id": "n1", "kind": "field"}], "outputs": {}}, frame)

    with pytest.raises(EvaluationError, match="Unsupported DAG node kind"):
        evaluate_dag({"nodes": [{"id": "n1", "kind": "unknown"}], "outputs": {}}, frame)

    with pytest.raises(EvaluationError, match="must have one child"):
        evaluate_dag({"nodes": [{"id": "n1", "kind": "unary", "ref": "-", "children": []}], "outputs": {}}, frame)

    with pytest.raises(UnsupportedOperatorError, match="Unsupported unary operator"):
        evaluate_dag(
            {
                "nodes": [
                    {"id": "n1", "kind": "field", "ref": "close"},
                    {"id": "n2", "kind": "unary", "ref": "~", "children": ["n1"]},
                ],
                "outputs": {},
            },
            frame,
        )

    with pytest.raises(EvaluationError, match="must have two children"):
        evaluate_dag(
            {
                "nodes": [
                    {"id": "n1", "kind": "field", "ref": "close"},
                    {"id": "n2", "kind": "binary", "ref": "+", "children": ["n1"]},
                ],
                "outputs": {},
            },
            frame,
        )

    with pytest.raises(UnsupportedOperatorError, match="Unsupported binary operator"):
        evaluate_dag(
            {
                "nodes": [
                    {"id": "n1", "kind": "field", "ref": "close"},
                    {"id": "n2", "kind": "binary", "ref": "%", "children": ["n1", "n1"]},
                ],
                "outputs": {},
            },
            frame,
        )

    with pytest.raises(EvaluationError, match="must have three children"):
        evaluate_dag(
            {
                "nodes": [
                    {"id": "n1", "kind": "field", "ref": "close"},
                    {"id": "n2", "kind": "ternary", "children": ["n1", "n1"]},
                ],
                "outputs": {},
            },
            frame,
        )

    with pytest.raises(UnsupportedOperatorError, match="Unsupported operator"):
        evaluate_dag(
            {
                "nodes": [
                    {"id": "n1", "kind": "field", "ref": "close"},
                    {"id": "n2", "kind": "call", "ref": "nonexistent_op", "children": ["n1"]},
                ],
                "outputs": {},
            },
            frame,
        )

    with pytest.raises(EvaluationError, match="was not evaluated before parent"):
        evaluate_dag(
            {
                "nodes": [
                    {"id": "n2", "kind": "call", "ref": "rank", "children": ["n1"]},
                ],
                "outputs": {},
            },
            frame,
        )


def test_delay_and_delta_follow_time_index_shift() -> None:
    dag_delay = {
        "nodes": [
            {"id": "c", "kind": "field", "ref": "close"},
            {"id": "lit2", "kind": "literal", "value": 2},
            {"id": "del", "kind": "call", "ref": "ts_delay", "children": ["c", "lit2"]},
        ],
        "outputs": {"final": "del"},
    }
    dag_delta = {
        "nodes": [
            {"id": "c", "kind": "field", "ref": "close"},
            {"id": "lit2", "kind": "literal", "value": 2},
            {"id": "dlt", "kind": "call", "ref": "ts_delta", "children": ["c", "lit2"]},
        ],
        "outputs": {"final": "dlt"},
    }
    dates = [date(2024, 1, i + 1) for i in range(5)]
    frame = pl.DataFrame({
        "date": dates * 3,
        "security_id": ["A"] * 5 + ["B"] * 5 + ["C"] * 5,
        "close": [1.0, 2.0, 3.0, 4.0, 5.0, 3.0, 4.0, 5.0, 6.0, 7.0, 2.0, 3.0, 1.0, 5.0, 4.0],
    }).sort(["security_id", "date"])

    delayed = evaluate_dag(dag_delay, frame)
    delta = evaluate_dag(dag_delta, frame)

    delayed_a = delayed.filter(pl.col("security_id") == "A")["del"].to_list()
    assert delayed_a[:2] == [None, None]
    assert delayed_a[2] == 1.0

    delta_a = delta.filter(pl.col("security_id") == "A")["dlt"].to_list()
    assert delta_a[:2] == [None, None]
    assert delta_a[2] == 2.0


def test_max_and_min_with_scalar_operand_evaluates() -> None:
    dag = {
        "nodes": [
            {"id": "close", "kind": "field", "ref": "close"},
            {"id": "lit4", "kind": "literal", "value": 4.0},
            {"id": "maxed", "kind": "call", "ref": "max", "children": ["close", "lit4"]},
            {"id": "minned", "kind": "call", "ref": "min", "children": ["close", "lit4"]},
        ],
        "outputs": {"maxed": "maxed", "minned": "minned"},
    }
    frame = pl.DataFrame({
        "date": [D0] * 3,
        "security_id": ["A", "B", "C"],
        "close": [1.0, 4.0, 5.0],
    })
    out = evaluate_dag(dag, frame)
    assert out["maxed"].to_list() == [4.0, 4.0, 5.0]
    assert out["minned"].to_list() == [1.0, 4.0, 4.0]


def test_max_with_scalar_operand_skips_nan_members() -> None:
    dag = {
        "nodes": [
            {"id": "close", "kind": "field", "ref": "close"},
            {"id": "lit4", "kind": "literal", "value": 4.0},
            {"id": "maxed", "kind": "call", "ref": "max", "children": ["close", "lit4"]},
        ],
        "outputs": {"maxed": "maxed"},
    }
    frame = pl.DataFrame({
        "date": [D0] * 3,
        "security_id": ["A", "B", "C"],
        "close": [1.0, None, 5.0],
    })
    out = evaluate_dag(dag, frame)
    assert out["maxed"].to_list() == [4.0, 4.0, 5.0]


def test_bucket_densify_group_idiom_from_official_docs_evaluates() -> None:
    d0 = date(2024, 1, 1)
    d1 = date(2024, 1, 2)
    b_fields = pl.DataFrame({
        "date": [d0, d0, d0, d0, d1, d1, d1, d1],
        "security_id": ["A", "B", "C", "D", "A", "B", "C", "D"],
        "close": [1.0, 1.0, 9.0, 9.0, 2.0, 2.0, 8.0, 8.0],
        "volume": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
    })
    dag = {
        "nodes": [
            {"id": "close", "kind": "field", "ref": "close"},
            {"id": "vol", "kind": "field", "ref": "volume"},
            {"id": "r_close", "kind": "call", "ref": "rank", "children": ["close"]},
            {"id": "b_range", "kind": "literal", "value": "0.0,1.0,0.1"},
            {"id": "asset_group", "kind": "call", "ref": "bucket", "children": ["r_close", "b_range"]},
            {"id": "dense_group", "kind": "call", "ref": "densify", "children": ["asset_group"]},
            {"id": "final", "kind": "call", "ref": "group_zscore", "children": ["vol", "dense_group"]},
        ],
        "outputs": {"alpha.final": "final"},
    }
    result = evaluate_dag(dag, b_fields)
    r0 = result.filter(pl.col("date") == d0)
    res_dict = dict(zip(r0["security_id"], r0["final"]))
    assert res_dict == {"A": pytest.approx(-1.0), "B": pytest.approx(1.0), "C": pytest.approx(-1.0), "D": pytest.approx(1.0)}


def test_bucket_result_is_accepted_directly_as_a_group_field_argument() -> None:
    d0 = date(2024, 1, 1)
    d1 = date(2024, 1, 2)
    b_fields = pl.DataFrame({
        "date": [d0, d0, d0, d0, d1, d1, d1, d1],
        "security_id": ["A", "B", "C", "D", "A", "B", "C", "D"],
        "close": [1.0, 1.0, 9.0, 9.0, 2.0, 2.0, 8.0, 8.0],
        "volume": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
    })
    dag = {
        "nodes": [
            {"id": "close", "kind": "field", "ref": "close"},
            {"id": "vol", "kind": "field", "ref": "volume"},
            {"id": "r_close", "kind": "call", "ref": "rank", "children": ["close"]},
            {"id": "b_range", "kind": "literal", "value": "0.0,1.0,0.1"},
            {"id": "asset_group", "kind": "call", "ref": "bucket", "children": ["r_close", "b_range"]},
            {"id": "dense_group", "kind": "call", "ref": "densify", "children": ["asset_group"]},
            {"id": "final", "kind": "call", "ref": "group_rank", "children": ["vol", "dense_group"]},
        ],
        "outputs": {"alpha.final": "final"},
    }
    result = evaluate_dag(dag, b_fields)
    r0 = result.filter(pl.col("date") == d0)
    res_dict = dict(zip(r0["security_id"], r0["final"]))
    assert res_dict == {"A": 0.0, "B": 1.0, "C": 0.0, "D": 1.0}


def test_node_with_only_constant_children_is_folded_not_aliased() -> None:
    frame = pl.DataFrame({
        "date": [D0] * 3,
        "security_id": ["A", "B", "C"],
        "close": [1.0, 2.0, 3.0],
    })
    dag = {
        "nodes": [
            {"id": "close", "kind": "field", "ref": "close"},
            {"id": "one", "kind": "literal", "value": 1},
            {"id": "neg_one", "kind": "unary", "ref": "-", "children": ["one"]},
            {"id": "flipped", "kind": "binary", "ref": "*", "children": ["close", "neg_one"]},
            {"id": "two", "kind": "literal", "value": 2},
            {"id": "three", "kind": "literal", "value": 3},
            {"id": "six", "kind": "binary", "ref": "*", "children": ["two", "three"]},
            {"id": "shifted", "kind": "binary", "ref": "+", "children": ["close", "six"]},
        ],
        "outputs": {"flipped": "flipped", "shifted": "shifted"},
    }
    out = evaluate_dag(dag, frame)
    assert out["flipped"].to_list() == [-1.0, -2.0, -3.0]
    assert out["shifted"].to_list() == [7.0, 8.0, 9.0]


def test_folded_constant_stays_a_scalar_operator_argument() -> None:
    frame = pl.DataFrame({
        "date": [date(2024, 1, d) for d in range(1, 7)],
        "security_id": ["A"] * 6,
        "close": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
    })
    nodes = [
        {"id": "close", "kind": "field", "ref": "close"},
        {"id": "two", "kind": "literal", "value": 2},
        {"id": "three", "kind": "literal", "value": 3},
        {"id": "six", "kind": "binary", "ref": "*", "children": ["two", "three"]},
        {"id": "folded", "kind": "call", "ref": "ts_mean", "children": ["close", "six"]},
        {"id": "lit6", "kind": "literal", "value": 6},
        {"id": "direct", "kind": "call", "ref": "ts_mean", "children": ["close", "lit6"]},
    ]
    out = evaluate_dag({"nodes": nodes, "outputs": {"folded": "folded"}}, frame)
    assert out["folded"].to_list() == out["direct"].to_list()
    assert "six" not in out.columns


def test_negative_literal_formula_compiles_and_evaluates_end_to_end() -> None:
    from alpha_dsl.serde import compile_alpha

    frame = pl.DataFrame({
        "date": [D0] * 3,
        "security_id": ["A", "B", "C"],
        "close": [1.0, 2.0, 3.0],
    })
    artifact = compile_alpha("close * -1", alpha_id="t")
    out = evaluate_dag(artifact.dag, frame)
    final = artifact.dag["outputs"]["t.final"]
    assert out[final].to_list() == [-1.0, -2.0, -3.0]
