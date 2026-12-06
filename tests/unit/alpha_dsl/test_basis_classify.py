from pathlib import Path

import pytest

from alpha_dsl import compile_alpha, compile_alpha_pool, load_catalog_dir
from alpha_dsl.basis import classify_dag, BINARY_OPERATOR_NAMES, UNARY_OPERATOR_NAMES

ROOT = Path(__file__).resolve().parents[3]
CATALOG = load_catalog_dir(ROOT / "configs" / "fields")

CASES = {
    "returns": ("INV", 0, 0), "close": ("HOM", 1, 0), "volume": ("HOM", 0, -1), "raw_close": ("INV", 0, 0),
    "close / open": ("INV", 0, 0), "close * volume": ("HOM", 1, -1), "close - vwap": ("HOM", 1, 0),
    "ts_mean(close, 20)": ("HOM", 1, 0), "ts_delta(close, 5) / close": ("INV", 0, 0),
    "ts_rank(close, 20)": ("INV", 0, 0), "rank(-returns)": ("INV", 0, 0), "volume / adv20": ("INV", 0, 0),
    "close > vwap": ("INV", 0, 0), "close > 5": ("GEN", 0, 0), "close + 1": ("GEN", 0, 0), "log(close)": ("GEN", 0, 0),
    "rank(close)": ("GEN", 0, 0), "ts_mean(close > 5, 20)": ("GEN", 0, 0), "ts_mean(rank(close), 20)": ("GEN", 0, 0),
    "power(close, 2)": ("HOM", 2, 0), "sqrt(close)": ("HOM", 0.5, 0), "ts_product(close, 3)": ("GEN", 0, 0),
    "ts_covariance(close, volume, 20)": ("HOM", 1, -1), "ts_regression(close, open, 20)": ("HOM", 1, 0),
    "trade_when(close > 5, close, -1)": ("INV", 0, 0), "if_else(returns > 0, close, open)": ("HOM", 1, 0),
    "if_else(close > 5, close, open)": ("GEN", 0, 0), "2 + 3": ("INV", 0, 0),
}


@pytest.mark.parametrize("expr", list(CASES))
def test_final_node_class(expr):
    art = compile_alpha(expr, field_catalog=CATALOG).to_dict()
    entry = art["basis"][art["dag"]["outputs"]["alpha.final"]]
    assert (entry["cls"], entry["p"], entry["q"]) == CASES[expr]


def test_lookback_accumulates_by_depth():
    art = compile_alpha("ts_mean(ts_delta(close, 5), 20)", field_catalog=CATALOG).to_dict()
    assert art["basis"][art["dag"]["outputs"]["alpha.final"]]["lb"] == 25
    assert art["dependencies"]["lookback_days"] == 25


def test_pool_basis_covers_every_node():
    art = compile_alpha_pool({"a": "rank(-ts_delta(close, 5))", "b": "ts_mean(close, 20) / close"},
                             field_catalog=CATALOG).to_dict()
    assert set(art["basis"]) == {n["id"] for n in art["dag"]["nodes"]}


def test_operator_name_tables_match_engine_dispatch():
    from alpha_engine.polars_evaluator import BINARY_DISPATCH, UNARY_DISPATCH
    assert BINARY_OPERATOR_NAMES == BINARY_DISPATCH
    assert UNARY_OPERATOR_NAMES == UNARY_DISPATCH


def _entry(expr):
    art = compile_alpha(expr, field_catalog=CATALOG).to_dict()
    return art["basis"][art["dag"]["outputs"]["alpha.final"]]


PINNED_GEN = [
    "close - 1", "add(close, 1)", "max(close, 5)", "close * (close > 5)", "abs(close - 100)", "sign(close - 100)",
    "ts_mean(close, 5) > 100", "ts_delay(close > 5, 3)", "ts_rank(close > 5, 5)", "rank(close)",
    "power(close, returns)", "power(2, close)", "-(close > 5)", "close > -5", "if_else(close, close, open)",
    "if_else(returns > 0, close, volume)", "close > open ? close : 5", "multiply(close, volume, filter=true)",
    "multiply(close, returns, filter=true)", "ts_product(close, 3)", "kth_element(close, 5, 1)",
    'group_rank(returns, bucket(close, range="0, 100, 10"))', "log(close)",
]
PINNED_INV = [
    "rank(close / open)", "if_else(close > open, 1, 0)", "trade_when(volume > adv20, close, -1)",
    "hump(close, 0.01)", "is_nan(close)", "close == close", "multiply(returns, returns, filter=true)",
    "not (close > open)", "sign(close)",
    "hump(close, 0.01) > 5",
]
PINNED_HOM = {
    "-close": (1, 0), "inverse(close)": (-1, 0), "2 / close": (-1, 0), "add(close, open, filter=true)": (1, 0),
    "ts_rank(volume, 5) * close": (1, 0), "returns > 0 ? close : open": (1, 0),
    "ts_mean(ts_delta(close, 5), 20)": (1, 0), "abs(close)": (1, 0),
}


@pytest.mark.parametrize("expr", PINNED_GEN)
def test_pinned_gen(expr):
    assert _entry(expr)["cls"] == "GEN", _entry(expr)


@pytest.mark.parametrize("expr", PINNED_INV)
def test_pinned_inv(expr):
    assert _entry(expr)["cls"] == "INV", _entry(expr)


@pytest.mark.parametrize("expr", list(PINNED_HOM))
def test_pinned_hom(expr):
    e = _entry(expr)
    assert (e["cls"], e["p"], e["q"]) == ("HOM", *PINNED_HOM[expr]), e


def test_group_backfill_is_a_windowed_operator():
    e = _entry("group_backfill(close, industry, 5)")
    assert (e["cls"], e["rule"], e["lb"]) == ("GEN", "ts_expand", 5)
    assert _entry("group_backfill(returns, industry, 5)")["cls"] == "INV"


def test_ts_backfill_rule_depends_on_operand():
    e = _entry("ts_backfill(close > 60, 3)")
    assert (e["cls"], e["rule"]) == ("INV", "stateful")
    e = _entry("ts_backfill(close, 3)")
    assert (e["cls"], e["p"], e["q"], e["rule"]) == ("HOM", 1, 0, "ts_linear")


def test_days_from_last_change_rule_depends_on_operand():
    assert _entry("days_from_last_change(close > 5)")["cls"] == "INV"
    assert _entry("days_from_last_change(close > 5)")["rule"] == "stateful"
    assert _entry("days_from_last_change(close)")["cls"] == "INV"
    assert _entry("days_from_last_change(close)")["rule"] == "ts_invariant"


def test_unknown_operator_node_is_gen():
    dag = {"nodes": [
        {"id": "f", "kind": "field", "value_type": "NUMERIC_MATRIX", "ref": "returns", "value": None, "children": []},
        {"id": "c", "kind": "call", "value_type": "NUMERIC_MATRIX", "ref": "no_such_operator", "value": None,
         "children": ["f"]},
    ], "outputs": {"a.final": "c"}}
    out = classify_dag(dag, {}, {})
    assert out["c"]["cls"] == "GEN"


def test_pool_node_classes():
    art = compile_alpha_pool({"a": "rank(-returns)", "b": "close"}, field_catalog=CATALOG).to_dict()
    outs = art["dag"]["outputs"]
    assert art["basis"][outs["a.final"]]["cls"] == "INV"
    b = art["basis"][outs["b.final"]]
    assert (b["cls"], b["p"], b["q"]) == ("HOM", 1, 0)


def test_lookback_for_window_in_third_argument():
    assert _entry("ts_corr(close, volume, 7)")["lb"] == 7


def test_lookback_three_level_nest():
    assert _entry("ts_mean(ts_corr(ts_delta(close, 3), volume, 7), 11)")["lb"] == 21


@pytest.mark.parametrize("expr,lb", [
    ("ts_regression(close, open, 5, lag=3)", 8), ("ts_regression(close, open, 5)", 5),
    ("ts_regression(close > 60, open, 5, lag=3, rettype=2)", 8), ("ts_regression(close, open, 5, 3)", 8),
    ("ts_mean(ts_regression(close, open, 5, lag=3), 4)", 12),
])
def test_lookback_of_ts_regression_includes_lag(expr, lb):
    art = compile_alpha(expr, field_catalog=CATALOG).to_dict()
    assert art["basis"][art["dag"]["outputs"]["alpha.final"]]["lb"] == lb
    assert art["dependencies"]["lookback_days"] == lb


def test_every_extra_lookback_argument_names_a_real_argument():
    from alpha_dsl.basis import LOOKBACK_EXTRA_ARGS
    from alpha_dsl.registry import default_operator_specs
    specs = default_operator_specs()
    for name, extra in LOOKBACK_EXTRA_ARGS.items():
        assert specs[name].lookback_arg_index is not None and not specs[name].variadic
        assert set(extra) <= {a.name for a in specs[name].args}


def test_compiler_rejects_non_literal_window_so_lb_never_disagrees_with_lookback_days():
    from alpha_dsl import SemanticError
    for expr in ("ts_regression(close, open, 2 + 3, lag=3)", "ts_regression(close, open, 2+3, 3)"):
        with pytest.raises(SemanticError, match="ts_regression"):
            compile_alpha(expr, field_catalog=CATALOG)


@pytest.mark.parametrize("rettype,expect_inv_x", [
    (0, (1, 0)), (1, (1, 0)), (2, (1, 0)), (3, (1, 0)), (4, (2, 0)),
    (5, (2, 0)), (6, "INV"), (7, (2, 0)), (8, (1, 0)), (9, (1, 0))
])
def test_ts_regression_degree_with_invariant_x(rettype, expect_inv_x):
    e = _entry(f"ts_regression(close, ts_step(1), 5, rettype={rettype})")
    if expect_inv_x == "INV":
        assert (e["cls"], e["p"], e["q"]) == ("INV", 0, 0)
    else:
        assert (e["cls"], e["p"], e["q"]) == ("HOM", *expect_inv_x)


def test_ts_regression_slope_degree_subtracts_x():
    e_slope = _entry("ts_regression(close, open, 5, rettype=2)")
    assert (e_slope["cls"], e_slope["p"], e_slope["q"]) == ("INV", 0, 0)

    e_stderr = _entry("ts_regression(close, open, 5, rettype=8)")
    assert (e_stderr["cls"], e_stderr["p"], e_stderr["q"]) == ("INV", 0, 0)

    e_res = _entry("ts_regression(close, open, 5, rettype=0)")
    assert (e_res["cls"], e_res["p"], e_res["q"]) == ("HOM", 1, 0)


def test_ts_regression_degree_with_volume_x():
    vol_spec = CATALOG.resolve("volume")
    px, qx = vol_spec.basis_price, vol_spec.basis_split
    e_slope = _entry("ts_regression(close, volume, 5, rettype=2)")
    assert (e_slope["cls"], e_slope["p"], e_slope["q"]) == ("HOM", 1 - px, 0 - qx)

    e_stderr = _entry("ts_regression(close, volume, 5, rettype=8)")
    assert (e_stderr["cls"], e_stderr["p"], e_stderr["q"]) == ("HOM", 1 - px, 0 - qx)

    e_res = _entry("ts_regression(close, volume, 5, rettype=0)")
    assert (e_res["cls"], e_res["p"], e_res["q"]) == ("HOM", 1, 0)


def test_ts_regression_rettype_keyword_equals_positional():
    e_kw = _entry("ts_regression(close, open, 5, rettype=2)")
    e_pos = _entry("ts_regression(close, open, 5, 0, 2)")
    assert (e_kw["cls"], e_kw["p"], e_kw["q"], e_kw["rule"], e_kw["lb"]) == \
           (e_pos["cls"], e_pos["p"], e_pos["q"], e_pos["rule"], e_pos["lb"])


def test_ts_regression_default_rettype_is_zero():
    e_default = _entry("ts_regression(close, open, 5)")
    e_zero = _entry("ts_regression(close, open, 5, rettype=0)")
    assert (e_default["cls"], e_default["p"], e_default["q"], e_default["rule"]) == \
           ("HOM", 1, 0, "ts_regression")
    assert (e_default["cls"], e_default["p"], e_default["q"]) == \
           (e_zero["cls"], e_zero["p"], e_zero["q"])


def test_ts_regression_gen_operand_stays_gen():
    e1 = _entry("ts_regression(close > 60, open, 5)")
    assert e1["cls"] == "GEN"
    assert e1["rule"] == "ts_regression"

    e2 = _entry("ts_regression(log(close), open, 5)")
    assert e2["cls"] == "GEN"
    assert e2["rule"] == "ts_regression"

    e3 = _entry("ts_regression(close, log(open), 5)")
    assert e3["cls"] == "GEN"
    assert e3["rule"] == "ts_regression"


def test_prompt_verification_expression():
    e = _entry("ts_regression(ts_delay(close, 21), ts_step(1), 105, 0, 8)")
    assert (e["cls"], e["p"], e["q"], e["rule"], e["lb"]) == ("HOM", 1, 0, "ts_regression", 126)

