import json

import pytest

from alpha_dsl import InMemoryFieldCatalog, SemanticError, analyze, build_dag, parse
from alpha_dsl.types import ValueType
from wq_e2e import cs_frame, run_expr, ts_frame

X = [2.0, 3.0, 4.0]


def test_nan_literal_is_missing_value():
    f = ts_frame(x=X)
    assert run_expr("if_else(x > 2, x, nan)", f) == [None, 3.0, 4.0]
    assert run_expr("nan", f) == [None, None, None]
    assert run_expr("is_nan(nan) + x * 0", f) == [1.0, 1.0, 1.0]


def test_nan_literal_propagates_through_infix():
    f = ts_frame(x=X)
    assert run_expr("x + nan", f) == [None, None, None]
    assert run_expr("x > nan", f) == [None, None, None]
    assert run_expr("2 + nan", f) == [None, None, None]


def test_nan_literal_not_accepted_as_window_length():
    catalog = InMemoryFieldCatalog({"x": ValueType.NUMERIC_MATRIX})
    with pytest.raises(SemanticError):
        analyze(parse("ts_mean(x, nan)"), catalog)


def test_nan_literal_dag_is_strict_json():
    catalog = InMemoryFieldCatalog({"x": ValueType.NUMERIC_MATRIX})
    dag = build_dag(analyze(parse("if_else(x > 2, x, nan)"), catalog)).to_dict()
    json.dumps(dag, allow_nan=False)


def test_constant_only_alpha_is_broadcast():
    f = ts_frame(x=X)
    assert run_expr("2 + 3", f) == [5.0, 5.0, 5.0]
    assert run_expr("2 ^ 3", f) == [8.0, 8.0, 8.0]
    assert run_expr("1 / 0", f) == [None, None, None]


def test_constant_in_matrix_argument():
    f = ts_frame(x=X)
    assert run_expr("abs(-2)", f) == [2.0, 2.0, 2.0]
    assert run_expr("abs(-2) * x", f) == [4.0, 6.0, 8.0]
    assert run_expr("ts_mean(2, 2)", f) == [None, 2.0, 2.0]
    assert run_expr("max(x, 3)", f) == [3.0, 3.0, 4.0]


def test_constant_cross_sectional_rank_is_all_ties():
    f = cs_frame(x=[1.0, 2.0, 3.0])
    assert run_expr("rank(2)", f) == [0.5, 0.5, 0.5]


def test_last_diff_value_window_one_compares_to_yesterday():
    f = ts_frame(x=[1.0, 2.0, 2.0])
    assert run_expr("last_diff_value(x, 1)", f) == [None, 1.0, None]
