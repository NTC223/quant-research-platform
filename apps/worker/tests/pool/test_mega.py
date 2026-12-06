import math
import numpy as np
import pytest

from app.pool.mega import (
    beta_cov,
    combine_positions,
    incremental_ir,
    marginal_psr,
    normalize_holdings,
    orders,
    p_minus_i,
)


def test_normalize_holdings():
    h = {"AAPL": 100.0, "MSFT": -300.0}
    normed = normalize_holdings(h)
    assert pytest.approx(normed["AAPL"]) == 0.25
    assert pytest.approx(normed["MSFT"]) == -0.75

    zero_h = {"AAPL": 0.0, "MSFT": 0.0}
    assert normalize_holdings(zero_h) == {"AAPL": 0.0, "MSFT": 0.0}

    assert normalize_holdings({}) == {}


def test_combine_bound_no_renormalize():
    holdings = {
        1: {
            "STOCK_A": 60.0,
            "STOCK_B": 8.0,
            "STOCK_C": 8.0,
            "STOCK_D": 8.0,
            "STOCK_E": 8.0,
            "STOCK_F": 8.0,
        }
    }
    weights = {1: 1.0}
    book = 100.0
    bound = 0.10

    res = combine_positions(weights, holdings, book=book, bound=bound)

    assert pytest.approx(res["STOCK_A"]) == 10.0
    assert pytest.approx(res["STOCK_B"]) == 8.0
    assert pytest.approx(res["STOCK_C"]) == 8.0
    assert pytest.approx(res["STOCK_D"]) == 8.0
    assert pytest.approx(res["STOCK_E"]) == 8.0
    assert pytest.approx(res["STOCK_F"]) == 8.0
    assert pytest.approx(sum(abs(v) for v in res.values())) == 50.0

    holdings_neg = {
        1: {
            "STOCK_A": -60.0,
            "STOCK_B": 8.0,
        }
    }
    res_neg = combine_positions(weights, holdings_neg, book=68.0, bound=0.10)
    assert pytest.approx(res_neg["STOCK_A"]) == -6.8
    assert pytest.approx(res_neg["STOCK_B"]) == 6.8


def test_orders():
    target = {"AAPL": 100.0, "MSFT": 50.0, "GOOG": 0.0}
    prev = {"AAPL": 100.0, "MSFT": 20.0, "TSLA": 30.0}

    ord_dict = orders(target, prev)
    assert "AAPL" not in ord_dict
    assert "GOOG" not in ord_dict
    assert pytest.approx(ord_dict["MSFT"]) == 30.0
    assert pytest.approx(ord_dict["TSLA"]) == -30.0


def test_beta_cov():
    np.random.seed(42)
    r_p = np.random.randn(200) * 0.01 + 0.001
    r_exact = 0.75 * r_p
    assert pytest.approx(beta_cov(r_exact, r_p)) == 0.75

    r = 0.75 * r_p + np.random.randn(200) * 0.001
    beta = beta_cov(r, r_p)
    expected_sample_beta = np.cov(r, r_p, ddof=1)[0, 1] / np.var(r_p, ddof=1)
    assert pytest.approx(beta) == expected_sample_beta

    assert beta_cov(r, np.zeros(200)) == 0.0


def test_marginal_psr_not_half_for_good_alpha():
    np.random.seed(42)
    n = 500
    r_p = np.random.randn(n) * 0.01
    noise = np.random.randn(n) * 0.002
    r = 0.5 * r_p + noise + 0.001

    psr_val = marginal_psr(r, r_p)
    assert psr_val > 0.95

    calls = []

    def custom_moments(u):
        calls.append(len(u))
        from app.pool.mega import _compute_moments

        return _compute_moments(u)

    psr_custom = marginal_psr(r, r_p, moments_fn=custom_moments)
    assert len(calls) == 1
    assert calls[0] == n
    assert psr_custom == psr_val


def test_incremental_ir_equals_residual_sharpe():
    np.random.seed(123)
    n = 300
    r_p_minus = np.random.randn(n) * 0.015 + 0.0005
    r = 0.35 * r_p_minus + np.random.randn(n) * 0.008 + 0.0008

    inc_ir = incremental_ir(r, r_p_minus)
    assert inc_ir is not None

    cov = np.cov(r, r_p_minus, ddof=1)[0, 1]
    var_p = np.var(r_p_minus, ddof=1)
    beta = cov / var_p
    u = r - beta * r_p_minus
    res_sr = float(np.mean(u) / np.std(u, ddof=1))

    assert math.isclose(inc_ir, res_sr, abs_tol=1e-9)

    r_p_zero = np.zeros(n)
    sr_i = float(np.mean(r) / np.std(r, ddof=1))
    assert math.isclose(incremental_ir(r, r_p_zero), sr_i, abs_tol=1e-9)

    r_const = np.ones(n) * 0.01
    assert incremental_ir(r_const, r_p_minus) is None

    assert incremental_ir(r, r) is None
    assert incremental_ir(r, -r) is None


def test_p_minus_i_single_alpha():
    r_p = np.array([0.01, -0.02, 0.015, 0.005])
    r_i = np.array([0.01, -0.02, 0.015, 0.005])

    res_scalar = p_minus_i(r_p, r_i, 1.0)
    assert np.all(res_scalar == 0.0)
    assert res_scalar.shape == r_p.shape

    res_neg_scalar = p_minus_i(r_p, r_i, -1.0)
    assert np.all(res_neg_scalar == 0.0)

    res_arr = p_minus_i(r_p, r_i, np.ones_like(r_p))
    assert np.all(res_arr == 0.0)

    r_1 = np.array([0.01, -0.01, 0.02])
    r_2 = np.array([0.02, 0.03, -0.01])
    r_combined = 0.4 * r_1 + 0.6 * r_2
    recovered_r2 = p_minus_i(r_combined, r_1, 0.4)
    assert np.allclose(recovered_r2, r_2, atol=1e-9)


def test_corr_on_common_days_not_diluted_by_private_days():
    import numpy as np
    from app.pool.mega import corr_on_common_days

    rng = np.random.default_rng(7)
    common, private = 300, 700
    z = rng.standard_normal(common)
    a_common = z
    b_common = 0.82 * z + np.sqrt(1 - 0.82**2) * rng.standard_normal(common)
    n_days = common + 2 * private
    x = np.zeros((2, n_days))
    m = np.zeros((2, n_days))
    x[0, :common], x[1, :common] = a_common, b_common
    m[:, :common] = 1.0
    x[0, common:common + private] = rng.standard_normal(private)
    m[0, common:common + private] = 1.0
    x[1, common + private:] = rng.standard_normal(private)
    m[1, common + private:] = 1.0

    zero_filled = np.corrcoef(x)[0, 1]
    assert zero_filled < 0.6

    c = corr_on_common_days(x, m, min_overlap=60)
    assert c[0, 1] == pytest.approx(np.corrcoef(a_common, b_common)[0, 1])
    assert c[0, 1] >= 0.6
    assert c[0, 1] == pytest.approx(c[1, 0])


def test_corr_on_common_days_too_few_common_days_is_zero():
    import numpy as np
    from app.pool.mega import corr_on_common_days

    x = np.array([[1.0, 2.0, 3.0, 0.0], [0.0, 2.0, 4.0, 5.0]])
    m = np.array([[1.0, 1.0, 1.0, 0.0], [0.0, 1.0, 1.0, 1.0]])
    assert corr_on_common_days(x, m, min_overlap=3)[0, 1] == 0.0
    assert corr_on_common_days(x, m, min_overlap=2)[0, 1] == pytest.approx(1.0)
