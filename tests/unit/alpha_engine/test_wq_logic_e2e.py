from wq_e2e import cs_frame, run_expr, ts_frame


def test_comparison_times_rank_compiles_and_is_one_zero():
    f = cs_frame(x=[1.0, 2.0, 3.0], v=[5.0, 1.0, 9.0], a=[2.0, 2.0, 2.0])
    assert run_expr("rank(x) * (v > a)", f) == [0.0, 0.0, 1.0]


def test_is_nan_example_from_wq_doc():
    f = cs_frame(sales=[3.0, None, 1.0])
    assert run_expr("if_else(is_nan(rank(sales)), 0.5, rank(sales))", f) == [1.0, 0.5, 0.0]


def test_if_else_numeric_condition():
    f = cs_frame(c=[2.0, -1.0, 0.0])
    assert run_expr("if_else(c, 1, 2)", f) == [1.0, 1.0, 2.0]


def test_ternary_numeric_condition():
    f = cs_frame(c=[2.0, -1.0, 0.0])
    assert run_expr("c ? 1 : 2", f) == [1.0, 1.0, 2.0]


def test_trade_when_wq_canonical_example_compiles_and_holds():
    f = ts_frame(e=[1.0, 0.0, 1.0, 0.0, 0.0], v=[1.0, 2.0, 3.0, 4.0, 5.0])
    assert run_expr("trade_when(e > 0, v, -1)", f) == [1.0, 1.0, 3.0, 3.0, 3.0]


def test_and_or_not_function_forms():
    f = cs_frame(a=[1.0, 1.0, -1.0, 0.0], b=[1.0, 0.0, -1.0, 0.0])
    assert run_expr("and(a, b)", f) == [1.0, 0.0, 1.0, 0.0]
    assert run_expr("or(a, b)", f) == [1.0, 1.0, 1.0, 0.0]
    assert run_expr("not(a)", f) == [0.0, 0.0, 0.0, 1.0]
    assert run_expr("a && b", f) == [1.0, 0.0, 1.0, 0.0]
    assert run_expr("!a", f) == [0.0, 0.0, 0.0, 1.0]


def test_logic_null_propagates():
    f = cs_frame(a=[1.0, None], b=[1.0, 1.0])
    assert run_expr("and(a, b)", f) == [1.0, None]


def test_group_field_equality_comparison():
    f = cs_frame(s=["a", "a", "b"], t=["a", "b", "b"])
    assert run_expr("s == t", f) == [1.0, 0.0, 1.0]
