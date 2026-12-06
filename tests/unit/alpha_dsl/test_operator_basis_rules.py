import datetime as dt

import polars as pl
import pytest

from alpha_dsl.registry import default_operator_specs, resolved_basis_rule

RULES = {
    "add": "same", "subtract": "same", "max": "same", "min": "same",
    "multiply": "mul", "divide": "div", "inverse": "inv", "power": "pow", "signed_power": "pow", "sqrt": "pow",
    "abs": "keep", "reverse": "keep", "pasteurize": "keep", "densify": "absolute",
    "sign": "sign", "and": "truth", "or": "truth", "not": "truth", "is_nan": "truth",
    "less": "cmp", "less_equal": "cmp", "greater": "cmp", "greater_equal": "cmp", "equal": "cmp", "not_equal": "cmp",
    "if_else": "if_else", "log": "absolute", "bucket": "absolute",
    "rank": "xs", "zscore": "xs", "scale": "xs", "normalize": "xs", "winsorize": "xs", "quantile": "xs",
    "group_backfill": "ts_expand", "group_mean": "xs", "group_neutralize": "xs", "group_rank": "xs", "group_scale": "xs",
    "group_zscore": "xs",
    "ts_delay": "ts_linear", "ts_delta": "ts_linear", "ts_mean": "ts_linear", "ts_sum": "ts_linear",
    "ts_decay_linear": "ts_linear", "ts_std_dev": "ts_linear", "ts_av_diff": "ts_linear", "ts_backfill": "ts_linear",
    "kth_element": "ts_expand", "last_diff_value": "ts_linear",
    "ts_rank": "ts_invariant", "ts_zscore": "ts_invariant", "ts_scale": "ts_invariant", "ts_quantile": "ts_invariant",
    "ts_arg_max": "ts_invariant", "ts_arg_min": "ts_invariant", "ts_corr": "ts_invariant",
    "ts_count_nans": "ts_invariant", "days_from_last_change": "ts_invariant",
    "ts_covariance": "ts_cov", "ts_product": "ts_expand", "ts_regression": "ts_regression", "ts_step": "ts_none",
    "trade_when": "stateful", "hump": "stateful",
}


def test_every_operator_has_the_decided_basis_rule():
    specs = default_operator_specs()
    assert set(specs) == set(RULES), sorted(set(specs) ^ set(RULES))
    for name, spec in specs.items():
        assert resolved_basis_rule(spec) == RULES[name], name


K = 3.7
UNARY_ARGS = {
    "ts_delay": (3,), "ts_delta": (3,), "ts_mean": (5,), "ts_sum": (5,), "ts_decay_linear": (5,),
    "ts_std_dev": (5,), "ts_av_diff": (5,), "ts_backfill": (5,),
    "last_diff_value": (5,), "ts_backfill_k": (5, 2),
    "ts_rank": (5,), "ts_zscore": (5,), "ts_scale": (5,), "ts_quantile": (5,),
    "ts_arg_max": (5,), "ts_arg_min": (5,), "ts_count_nans": (5,), "days_from_last_change": (),
}
CASES = [(n, a, {}) for n, a in UNARY_ARGS.items()] + [
    ("ts_corr", None, {}),
]


def _frame() -> pl.DataFrame:
    n = 40
    rows = []
    for sec, mult in (("A", 1.0), ("B", 2.3), ("C", 1.7)):
        for i in range(n):
            v = mult * (10 + ((i * 7) % 11) + 0.37 * i)
            if i in (6, 7, 21):
                v = None
            if sec == "C":
                if 10 <= i < 20:
                    v = mult * 12.5
                elif i >= 20:
                    v = mult * (3.0 + (i % 3))
            rows.append((sec, dt.date(2024, 1, 1) + dt.timedelta(days=i), v,
                         mult * (5 + ((i * 5) % 13) + 0.11 * i)))
    return pl.DataFrame(rows, schema=["security_id", "date", "x", "y"], orient="row").sort(["security_id", "date"])


def _run(name, args, kw, k):
    from alpha_engine import POLARS_OPERATORS
    from alpha_engine.polars_evaluator import _canonical
    df = _frame().with_columns((pl.col("x") * k).alias("xs"), (pl.col("y") * k).alias("ys"))
    if name == "ts_backfill_k":
        name = "ts_backfill"
    op = POLARS_OPERATORS[name]
    if name == "ts_corr":
        e = op(pl.col("xs"), pl.col("ys"), 5)
    else:
        e = op(pl.col("xs"), *args, **kw)
    return df.select(_canonical(e).alias("o"))["o"].to_list()


@pytest.mark.parametrize("name,args,kw", CASES, ids=lambda v: str(v))
def test_scaling_matches_declared_rule(name, args, kw):
    rule = resolved_basis_rule(default_operator_specs()["ts_backfill" if name == "ts_backfill_k" else name])
    base = _run(name, args, kw, 1.0)
    scaled = _run(name, args, kw, K)
    assert any(v is not None for v in base)
    for b, s in zip(base, scaled):
        if b is None or (isinstance(b, float) and b != b):
            assert s is None or s != s, (name, b, s)
            continue
        want = K * b if rule == "ts_linear" else b
        assert s == pytest.approx(want, abs=1e-9, rel=1e-9), (name, rule, b, s)


def test_cases_cover_every_linear_and_invariant_operator():
    covered = {
        "ts_backfill" if (c.values[0] if hasattr(c, "values") else c[0]) == "ts_backfill_k"
        else (c.values[0] if hasattr(c, "values") else c[0])
        for c in CASES
    }
    declared = {n for n, r in RULES.items() if r in ("ts_linear", "ts_invariant")}
    assert covered == declared, sorted(covered ^ declared)


def test_kth_element_is_not_linear_when_ignore_has_a_nonzero_number():
    from alpha_engine import POLARS_OPERATORS
    df = pl.DataFrame({
        "security_id": ["A"] * 3,
        "date": [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(3)],
        "x": [5.0, 6.0, 7.0],
    })
    op = POLARS_OPERATORS["kth_element"]
    base = df.select(op(pl.col("x"), 3, 1, ignore="NaN 5").alias("o"))["o"].to_list()
    scaled = df.select(op(pl.col("x") * K, 3, 1, ignore="NaN 5").alias("o"))["o"].to_list()
    assert base[0] is None
    assert scaled[0] is not None
    linear = [None if b is None else K * b for b in base]
    assert scaled != linear, (base, scaled)


def test_ts_product_is_not_homogeneous_when_the_window_has_a_null():
    from alpha_engine import POLARS_OPERATORS
    vals = [2.0, None, 3.0, 5.0, 7.0, 11.0]
    df = pl.DataFrame({
        "security_id": ["A"] * 6,
        "date": [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(6)],
        "x": vals,
    })
    op = POLARS_OPERATORS["ts_product"]
    scale = 0.25
    base = df.select(op(pl.col("x"), 3).alias("o"))["o"].to_list()
    scaled = df.select(op(pl.col("x") * scale, 3).alias("o"))["o"].to_list()
    differs = [
        i for i in (1, 2, 3)
        if base[i] is not None and scaled[i] is not None
        and abs(scaled[i] - scale ** 3 * base[i]) > 1e-9
    ]
    assert differs, (base, scaled)
