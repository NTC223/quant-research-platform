from fractions import Fraction
import polars as pl
import pytest

from alpha_engine.polars_ops.timeseries import _ts_regression


def _calc_exact_regression(x_fracs: list[Fraction], y_fracs: list[Fraction]):
    n = Fraction(len(x_fracs))
    mx = sum(x_fracs) / n
    my = sum(y_fracs) / n
    cx = [xi - mx for xi in x_fracs]
    cy = [yi - my for yi in y_fracs]
    ss_xx = sum(c * c for c in cx)
    ss_yy = sum(c * c for c in cy)
    ss_xy = sum(cxi * cyi for cxi, cyi in zip(cx, cy))
    beta = ss_xy / ss_xx
    alpha = my - beta * mx
    y_hat = my + beta * (x_fracs[-1] - mx)
    residual = y_fracs[-1] - y_hat
    diff_y = [cyi - beta * cxi for cxi, cyi in zip(cx, cy)]
    sse = sum(d * d for d in diff_y)
    sst = ss_yy
    r2 = Fraction(1) - sse / sst if sst != 0 else Fraction(0)
    return {
        "slope": beta,
        "intercept": alpha,
        "residual": residual,
        "sse": sse,
        "r2": r2,
    }


def test_ts_regression_precision_near_constant():
    k = Fraction("1.25")
    x_fracs = [Fraction(1000000) + Fraction(i, 10) * k for i in range(1, 6)]
    y_fracs = [
        Fraction(2) * (Fraction(i, 10) * k) + Fraction(1) + Fraction((-1) ** i, 1000)
        for i in range(1, 6)
    ]
    exact = _calc_exact_regression(x_fracs, y_fracs)

    df = pl.DataFrame({
        "security_id": ["A"] * 5,
        "date": [f"2024-01-0{i+1}" for i in range(5)],
        "x": [float(xi) for xi in x_fracs],
        "y": [float(yi) for yi in y_fracs],
    })

    rettype_map = {
        "slope": 2,
        "intercept": 1,
        "residual": 0,
        "sse": 4,
        "r2": 6,
    }

    for metric, rettype in rettype_map.items():
        val = df.select(
            _ts_regression(pl.col("y"), pl.col("x"), 5, 0, rettype).over("security_id")
        ).to_series()[-1]
        exact_val = float(exact[metric])
        scale = abs(exact_val) if abs(exact_val) > 0 else 1.0
        norm_err = abs(val - exact_val) / scale
        assert norm_err <= 1e-12, (
            f"{metric} (rettype={rettype}) sai số chuẩn hoá {norm_err:.2e} > 1e-12 "
            f"(engine={val}, exact={exact_val})"
        )


def test_ts_regression_precision_two_points():
    x_floats = [1000000.0, 1000000.3]
    y_floats = [3.5, 7.2]
    x_fracs = [Fraction.from_float(x) for x in x_floats]
    y_fracs = [Fraction.from_float(y) for y in y_floats]
    exact = _calc_exact_regression(x_fracs, y_fracs)

    df = pl.DataFrame({
        "security_id": ["A"] * 2,
        "date": ["2024-01-01", "2024-01-02"],
        "x": x_floats,
        "y": y_floats,
    })

    rettype_map = {
        "slope": 2,
        "intercept": 1,
        "residual": 0,
        "sse": 4,
        "r2": 6,
    }

    for metric, rettype in rettype_map.items():
        val = df.select(
            _ts_regression(pl.col("y"), pl.col("x"), 2, 0, rettype).over("security_id")
        ).to_series()[-1]
        exact_val = float(exact[metric])
        scale = abs(exact_val) if abs(exact_val) > 0 else 1.0
        norm_err = abs(val - exact_val) / scale
        assert norm_err <= 1e-12, (
            f"{metric} (rettype={rettype}) sai số chuẩn hoá {norm_err:.2e} > 1e-12 "
            f"(engine={val}, exact={exact_val})"
        )
