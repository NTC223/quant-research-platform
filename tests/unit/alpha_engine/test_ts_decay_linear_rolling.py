import numpy as np
import polars as pl
import pytest
from alpha_engine.entity import ENTITY_KEY
from alpha_engine.polars_ops.timeseries import _ts_decay_linear


def _old(x, d, dense=False):
    d = int(d); denom = d * (d + 1) / 2
    terms = [(d - k) * (x.shift(k) if dense else pl.coalesce(x.shift(k), 0.0)) for k in range(d)]
    s = terms[0]
    for t in terms[1:]:
        s = s + t
    return pl.when(pl.int_range(pl.len()) >= d - 1).then(s / denom).otherwise(None).over(ENTITY_KEY)


@pytest.mark.parametrize("d", [1, 5, 60])
@pytest.mark.parametrize("dense", [False, True])
@pytest.mark.parametrize("scale", [1.0, 1e7])
@pytest.mark.parametrize("nan_as_null", [True, False])
def test_matches_old_implementation(d, dense, scale, nan_as_null):
    rng = np.random.default_rng(d)
    n = 2600
    vals = rng.normal(size=2 * n) * scale
    vals[rng.random(2 * n) < 0.05] = np.nan
    df = pl.DataFrame({ENTITY_KEY: ["A"] * n + ["B"] * n, "x": vals})
    if nan_as_null:
        df = df.with_columns(pl.col("x").fill_nan(None))
    out = df.select(new=_ts_decay_linear(pl.col("x"), d, dense), old=_old(pl.col("x"), d, dense))
    new, old = out["new"].to_numpy(), out["old"].to_numpy()
    assert np.array_equal(np.isnan(new), np.isnan(old))
    tol = 1e-9 * np.nanmax(np.abs(vals))
    assert np.nanmax(np.abs(new - old) - 1e-9 * np.abs(old)) <= tol


def test_dense_recovers_after_window():
    df = pl.DataFrame({ENTITY_KEY: ["A"] * 8, "x": [1.0, 2.0, None, 4.0, 5.0, 6.0, 7.0, 8.0]})
    out = df.select(_ts_decay_linear(pl.col("x"), 3, dense=True).alias("x"))["x"].to_list()
    assert out[:5] == [None] * 5 and out[5] == pytest.approx((3 * 6 + 2 * 5 + 4) / 6)


def test_plan_size_does_not_grow_with_d():
    df = pl.DataFrame({ENTITY_KEY: ["A"] * 100, "x": [float(i) for i in range(100)]})
    size = lambda d: len(df.lazy().select(_ts_decay_linear(pl.col("x"), d)).explain())
    assert size(60) - size(5) < 50
