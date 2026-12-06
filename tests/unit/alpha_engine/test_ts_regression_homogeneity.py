import math
import numpy as np
import pytest

from alpha_engine.polars_ops.timeseries import _ts_regression_kernel


def test_hand_computed_ols():
    wy = np.array([[2.0, 4.0, 5.0, 4.0, 5.0]])
    wx = np.array([[1.0, 2.0, 3.0, 4.0, 5.0]])

    expected = {
        0: -0.2,
        1: 2.2,
        2: 0.6,
        3: 5.2,
        4: 2.4,
        5: 6.0,
        6: 0.6,
        7: 0.8,
        8: math.sqrt(0.8 / 10.0),
        9: math.sqrt(0.8 * (1.0 / 5.0 + 9.0 / 10.0)),
    }
    for rettype, want in expected.items():
        res = _ts_regression_kernel(wy, wx, rettype)
        assert res[0] == pytest.approx(want, rel=1e-12, abs=1e-12), f"rettype {rettype} failed"


@pytest.mark.parametrize("rettype,pa,pb", [
    (0, 1, 0), (1, 1, 0), (2, 1, -1), (3, 1, 0), (4, 2, 0),
    (5, 2, 0), (6, 0, 0), (7, 2, 0), (8, 1, -1), (9, 1, 0)
])
def test_kernel_is_homogeneous(rettype, pa, pb):
    rng = np.random.default_rng(42)
    shape = (100, 20)
    wy = rng.normal(10.0, 2.0, size=shape)
    wx = rng.normal(5.0, 1.5, size=shape)

    nan_mask_y = rng.uniform(size=shape) < 0.15
    nan_mask_x = rng.uniform(size=shape) < 0.15
    wy[nan_mask_y] = np.nan
    wx[nan_mask_x] = np.nan

    a = 3.7
    b = 0.25

    res_orig = _ts_regression_kernel(wy, wx, rettype)
    res_scaled = _ts_regression_kernel(a * wy, b * wx, rettype)

    factor = (a ** pa) * (b ** pb)
    expected = factor * res_orig

    orig_nan = np.isnan(res_orig)
    scaled_nan = np.isnan(res_scaled)
    np.testing.assert_array_equal(orig_nan, scaled_nan)

    valid = ~orig_nan
    assert valid.sum() > 0, "Phải có ít nhất một ô hợp lệ"
    np.testing.assert_allclose(res_scaled[valid], expected[valid], rtol=1e-9, atol=1e-12)
