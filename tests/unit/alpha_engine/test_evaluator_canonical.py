import polars as pl

from alpha_engine.polars_evaluator import BINARY_DISPATCH, UNARY_DISPATCH, evaluate_dag
from wq_e2e import D0


def _frame():
    return pl.DataFrame({"date": [D0] * 3, "security_id": ["a", "b", "c"],
                         "x": [1.0, 0.0, 2.0], "y": [0.0, 0.0, 1.0]})


def _dag(kind, ref, children, extra_nodes):
    return {"nodes": extra_nodes + [{"id": "r", "kind": kind, "ref": ref, "children": children,
                                     "value_type": "NUMERIC_MATRIX"}],
            "outputs": {"alpha.final": "r"}}


FIELDS = [{"id": "fx", "kind": "field", "ref": "x", "value_type": "NUMERIC_MATRIX"},
          {"id": "fy", "kind": "field", "ref": "y", "value_type": "NUMERIC_MATRIX"}]


def test_infix_divide_matches_divide_operator():
    out = evaluate_dag(_dag("binary", "/", ["fx", "fy"], FIELDS), _frame())
    assert out["r"].to_list() == [0.0, 0.0, 2.0]
    assert out["r"].dtype == pl.Float64


def test_comparison_node_is_float_one_zero():
    out = evaluate_dag(_dag("binary", ">", ["fx", "fy"], FIELDS), _frame())
    assert out["r"].to_list() == [1.0, 0.0, 1.0]


def test_zero_over_zero_is_zero_not_nan():
    dag = {"nodes": FIELDS + [
        {"id": "q", "kind": "binary", "ref": "/", "children": ["fy", "fy"], "value_type": "NUMERIC_MATRIX"},
        {"id": "r", "kind": "call", "ref": "is_nan", "children": ["q"], "value_type": "NUMERIC_MATRIX"}],
        "outputs": {"alpha.final": "r"}}
    assert evaluate_dag(dag, _frame())["r"].to_list() == [0.0, 0.0, 0.0]


def test_dispatch_tables_cover_every_infix_symbol():
    assert set(BINARY_DISPATCH) == {"+", "-", "*", "/", "**", "<", "<=", ">", ">=", "==", "!=", "and", "or"}
    assert set(UNARY_DISPATCH) == {"-", "not"}


def _lit(nid, v):
    return {"id": nid, "kind": "literal", "value": v, "value_type": "SCALAR"}


def test_constant_folding_divide_by_zero_is_null_not_crash():
    dag = {"nodes": [FIELDS[0], _lit("a", 1), _lit("b", 0),
                     {"id": "q", "kind": "binary", "ref": "/", "children": ["a", "b"], "value_type": "SCALAR"},
                     {"id": "r", "kind": "binary", "ref": "+", "children": ["fx", "q"], "value_type": "NUMERIC_MATRIX"}],
           "outputs": {"alpha.final": "r"}}
    assert evaluate_dag(dag, _frame())["r"].to_list() == [None, None, None]


def test_constant_comparison_folds_to_float():
    dag = {"nodes": [_lit("a", 2), _lit("b", 1),
                     {"id": "q", "kind": "binary", "ref": ">", "children": ["a", "b"], "value_type": "SCALAR"},
                     FIELDS[0],
                     {"id": "r", "kind": "binary", "ref": "*", "children": ["fx", "q"], "value_type": "NUMERIC_MATRIX"}],
           "outputs": {"alpha.final": "r"}}
    assert evaluate_dag(dag, _frame())["r"].to_list() == [1.0, 0.0, 2.0]


def test_constant_power_of_negative_base_is_null():
    dag = {"nodes": [_lit("a", -8), _lit("b", 0.5),
                     {"id": "q", "kind": "binary", "ref": "**", "children": ["a", "b"], "value_type": "SCALAR"},
                     FIELDS[0],
                     {"id": "r", "kind": "binary", "ref": "+", "children": ["fx", "q"], "value_type": "NUMERIC_MATRIX"}],
           "outputs": {"alpha.final": "r"}}
    assert evaluate_dag(dag, _frame())["r"].to_list() == [None, None, None]
