from __future__ import annotations

import math

import polars as pl
import pytest

from alpha_dsl import SemanticError
from alpha_engine.polars_evaluator import evaluate_artifact
from alpha_engine.polars_ops.windowed import WINDOWED_OPERATORS
from test_asof_evaluator import DAYS, ENGINE, _compile

CUTS = [DAYS[i] for i in (2, 4, 6, 7, 8, 12, 20)]

_TEMPLATES = [
    "ts_delay({x}, 3)", "ts_delta({x}, 3)", "ts_mean({x}, 5)", "ts_sum({x}, 5)", "ts_std_dev({x}, 5)",
    "ts_rank({x}, 5)", "ts_zscore({x}, 5)", "ts_scale({x}, 5)", "ts_decay_linear({x}, 5)",
    "ts_corr({x}, volume, 5)", "ts_covariance({x}, volume, 5)", "ts_count_nans({x}, 5)", "ts_av_diff({x}, 5)",
    "ts_product({x} + 1, 5)", "ts_arg_max({x}, 5)", "ts_arg_min({x}, 5)", "ts_quantile({x}, 5)",
    "ts_regression({x}, volume, 5, lag=2)", "kth_element({x}, 5, 1)", "kth_element({x}, 5, 2)",
    "last_diff_value({x}, 5)", "ts_backfill({x}, 5)", "ts_backfill({x}, 5, k=2)", "days_from_last_change({x})",
    "trade_when({x} > 0, {x}, -1)", "hump(rank({x}), hump=0.01)", "group_backfill({x}, industry, 5)",
    "group_neutralize({x}, industry)", "rank({x})", "zscore({x})",
]
EXPRS = [t.format(x=x) for x in ("close", "returns", "volume") for t in _TEMPLATES]


def _run(expr: str, frame: pl.DataFrame) -> pl.DataFrame:
    art = _compile(expr)
    out = evaluate_artifact(art, frame)
    oid = art["dag"]["outputs"]["alpha.final"]
    return out.select("date", "security_id", pl.col(oid).alias("v"))


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return abs(a - b) <= 1e-9 * max(1.0, abs(a))


@pytest.mark.parametrize("expr", EXPRS)
def test_value_at_t_does_not_depend_on_data_after_t(expr: str) -> None:
    full = _run(expr, ENGINE)
    for cut in CUTS:
        part = _run(expr, ENGINE.filter(pl.col("date") <= cut))
        joined = full.filter(pl.col("date") <= cut).join(part, on=["date", "security_id"], suffix="_cut")
        bad = [r for r in joined.iter_rows(named=True) if not _same(r["v"], r["v_cut"])]
        assert not bad, f"{expr}: cắt ở {cut} đổi {len(bad)} ô, ví dụ {bad[0]}"


@pytest.mark.parametrize("source", [
    "ts_backfill(returns, 5, k=0)", "ts_backfill(returns, 5, k=0.5)", "ts_backfill(returns, 5, 0)",
    "ts_backfill(returns, 5, k=1.5)", "kth_element(returns, 5, 0)", "kth_element(returns, 5, 0.5)",
    "kth_element(returns, 5, k=0)",
])
def test_dsl_rejects_k_below_one_or_fractional(source: str) -> None:
    with pytest.raises(SemanticError, match="positive integer"):
        _compile(source)


@pytest.mark.parametrize("op,args", [
    ("ts_backfill", (5, 0)), ("ts_backfill", (5, 0.5)), ("ts_backfill", (5, -1)),
    ("kth_element", (5, 0)), ("kth_element", (5, -1)), ("kth_element", (5, 0.5)),
])
def test_engine_rejects_k_below_one(op: str, args: tuple) -> None:
    with pytest.raises(ValueError, match="k must be"):
        WINDOWED_OPERATORS[op](pl.col("returns"), *args)


def test_ts_backfill_fills_hole_from_the_past() -> None:
    sid_rows = ENGINE.filter(pl.col("returns").is_null() & (pl.col("date") > DAYS[1]))
    assert sid_rows.height > 0, "fixture phải có ô null giữa chuỗi"
    out = _run("ts_backfill(returns, 5)", ENGINE).sort(["security_id", "date"])
    src = ENGINE.select("date", "security_id", "returns").sort(["security_id", "date"])
    merged = out.join(src, on=["date", "security_id"]).with_columns(
        prev=pl.col("returns").forward_fill().over("security_id"))
    holes = merged.filter(pl.col("returns").is_null() & pl.col("v").is_not_null())
    assert holes.height > 0
    assert (holes["v"] == holes["prev"]).all()
