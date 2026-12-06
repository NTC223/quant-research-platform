import pytest

from wq_e2e import run_expr, ts_frame

X = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
Y_WITH_GAP = [3.0, 5.0, None, 9.0, 11.0, 13.0]


@pytest.mark.parametrize("rettype, expected", [(1, 1.0), (2, 2.0), (6, 1.0)])
def test_valid_pairs_ignore_nan(rettype, expected):
    f = ts_frame(x=X, y=Y_WITH_GAP)
    assert run_expr(f"ts_regression(y, x, 5, rettype={rettype})", f)[-1] == pytest.approx(expected)


def test_residual_and_estimate_today():
    f = ts_frame(x=X, y=Y_WITH_GAP)
    assert run_expr("ts_regression(y, x, 5, rettype=0)", f)[-1] == pytest.approx(0.0, abs=1e-9)
    assert run_expr("ts_regression(y, x, 5, rettype=3)", f)[-1] == pytest.approx(13.0)


def test_residual_null_when_today_pair_invalid():
    f = ts_frame(x=X, y=[3.0, 5.0, 7.0, 9.0, 11.0, None])
    assert run_expr("ts_regression(y, x, 5, rettype=0)", f)[-1] is None


def test_mse_uses_n_minus_two_with_valid_count():
    f = ts_frame(x=X, y=[3.0, 5.0, None, 9.0, 12.0, 13.0])
    xs, ys = [2.0, 4.0, 5.0, 6.0], [5.0, 9.0, 12.0, 13.0]
    n = 4
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((a - mx) ** 2 for a in xs)
    sxy = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
    beta = sxy / sxx
    alpha = my - beta * mx
    sse = sum((b - alpha - beta * a) ** 2 for a, b in zip(xs, ys))
    assert run_expr("ts_regression(y, x, 5, rettype=7)", f)[-1] == pytest.approx(sse / (n - 2), abs=1e-6)
    assert run_expr("ts_regression(y, x, 5, rettype=8)", f)[-1] == pytest.approx((sse / (n - 2) / sxx) ** 0.5, abs=1e-6)


def test_too_few_pairs_is_null():
    f = ts_frame(x=[1.0, 2.0, 3.0, 4.0], y=[None, None, 5.0, 7.0])
    assert run_expr("ts_regression(y, x, 4, rettype=2)", f)[-1] == pytest.approx(2.0)
    assert run_expr("ts_regression(y, x, 4, rettype=7)", f)[-1] is None
    g = ts_frame(x=[1.0, 2.0], y=[None, 5.0])
    assert run_expr("ts_regression(y, x, 2, rettype=2)", g)[-1] is None


@pytest.mark.parametrize("rettype", list(range(10)))
def test_constant_x_returns_all_null(rettype):
    f = ts_frame(x=[1000.0, 0.1, 0.1, 0.1, 0.1], y=[1.0, 3.0, 5.0, 7.0, 9.0])
    assert run_expr(f"ts_regression(y, x, 3, rettype={rettype})", f)[-2:] == [None, None]


def test_small_scale_non_degenerate_x():
    f = ts_frame(x=[1e-6, 2e-6, 3e-6, 4e-6], y=[1.0, 3.0, 5.0, 7.0])
    assert run_expr("ts_regression(y, x, 3, rettype=2)", f)[-1] == pytest.approx(2e6, rel=1e-6)


def test_small_variation_real_data_not_null():
    x = [100.0, 100.001, 100.002, 100.003]
    y = [2.0 * val + 1.0 for val in x]
    f = ts_frame(x=x, y=y)
    assert run_expr("ts_regression(y, x, 3, rettype=2)", f)[-1] == pytest.approx(2.0, rel=1e-3)


def test_window_sliding_past_large_values_constant_is_null():
    x = [5000.0, 9000.0, 3000.0, 0.3, 0.3, 0.3, 0.3]
    y = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]
    f = ts_frame(x=x, y=y)
    assert run_expr("ts_regression(y, x, 3, rettype=2)", f)[-2:] == [None, None]


def test_estimate_computed_when_today_y_nan_but_x_valid():
    f = ts_frame(x=X, y=[3.0, 5.0, 7.0, 9.0, 11.0, None])
    assert run_expr("ts_regression(y, x, 5, rettype=3)", f)[-1] == pytest.approx(13.0)


def test_estimate_null_when_today_x_nan():
    f = ts_frame(x=[1.0, 2.0, 3.0, 4.0, 5.0, None], y=[3.0, 5.0, 7.0, 9.0, 11.0, 13.0])
    assert run_expr("ts_regression(y, x, 5, rettype=3)", f)[-1] is None


def test_r_squared_null_when_y_constant():
    f = ts_frame(x=X, y=[1.0] * 6)
    assert run_expr("ts_regression(y, x, 5, rettype=6)", f)[-1] is None
