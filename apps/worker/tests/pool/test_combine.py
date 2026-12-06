import numpy as np
import pytest

from app.pool.combine import markowitz_shrink_weights, mega_weights, s2_weights


def _reference_s2_weights(e_r: np.ndarray, ret: np.ndarray, rm_overall: bool = True) -> np.ndarray:
    s = np.std(ret, axis=1, ddof=1)
    x = ret - np.mean(ret, axis=1, keepdims=True)
    y = x / s[:, None]
    y = y[:, :-1]
    if rm_overall:
        y = y - np.mean(y, axis=0, keepdims=True)
        y = y[:, :-1]
    er = (e_r / s)[:, None]
    w = y.T @ er
    w = np.linalg.solve(y.T @ y, w)
    w = er - y @ w
    w = w / s[:, None]
    w = w / np.sum(np.abs(w))
    return w.flatten()


def test_s2_matches_reference_port():
    rng = np.random.default_rng(20261020)
    n, m = 600, 250
    ret = rng.standard_normal((n, m + 1))
    e = rng.standard_normal(n)

    w_ref = _reference_s2_weights(e, ret, rm_overall=True)
    w_prod = s2_weights(ret, e)

    assert w_prod.shape == (n,)
    assert np.allclose(w_prod, w_ref, atol=1e-10)


def test_sum_abs_is_one():
    rng = np.random.default_rng(42)

    n_s2, m = 600, 250
    ret_s2 = rng.standard_normal((n_s2, m + 1))
    e_s2 = rng.standard_normal(n_s2)
    w_s2 = s2_weights(ret_s2, e_s2)
    assert np.isclose(np.sum(np.abs(w_s2)), 1.0, atol=1e-12)

    n_mw = 50
    ret_mw = rng.standard_normal((n_mw, m + 1))
    e_mw = rng.standard_normal(n_mw)
    w_mw = markowitz_shrink_weights(ret_mw, e_mw)
    assert np.isclose(np.sum(np.abs(w_mw)), 1.0, atol=1e-12)


def test_duplicates_get_equal_weight():
    rng = np.random.default_rng(12345)
    n, m = 600, 250
    ret = rng.standard_normal((n, m + 1))
    e = rng.standard_normal(n)

    ret[1] = ret[0]
    ret[2] = ret[0]
    e[1] = e[0]
    e[2] = e[0]

    w_s2 = s2_weights(ret, e)
    assert np.isclose(w_s2[0], w_s2[1], atol=1e-12)
    assert np.isclose(w_s2[1], w_s2[2], atol=1e-12)

    ret_small = ret[:30]
    e_small = e[:30]
    w_mw = markowitz_shrink_weights(ret_small, e_small)
    assert np.isclose(w_mw[0], w_mw[1], atol=1e-12)
    assert np.isclose(w_mw[1], w_mw[2], atol=1e-12)


def test_switch_at_threshold():
    rng = np.random.default_rng(777)
    m = 250
    small_n_factor = 2

    n_500 = 500
    ret_500 = rng.standard_normal((n_500, m + 1))
    e_500 = rng.standard_normal(n_500)
    w_500, method_500 = mega_weights(ret_500, e_500, m=m, small_n_factor=small_n_factor)
    assert method_500 == "markowitz_shrink"
    assert w_500.shape == (n_500,)
    assert np.isclose(np.sum(np.abs(w_500)), 1.0, atol=1e-10)

    n_501 = 501
    ret_501 = rng.standard_normal((n_501, m + 1))
    e_501 = rng.standard_normal(n_501)
    w_501, method_501 = mega_weights(ret_501, e_501, m=m, small_n_factor=small_n_factor)
    assert method_501 == "s2_regression"
    assert w_501.shape == (n_501,)
    assert np.isclose(np.sum(np.abs(w_501)), 1.0, atol=1e-10)


def test_zero_sigma_alpha_gets_zero():
    rng = np.random.default_rng(999)
    m = 250
    small_n_factor = 2
    n = 10
    ret = rng.standard_normal((n, m + 1))
    e = rng.standard_normal(n)

    ret[2, :] = 0.0
    ret[5, :] = 1.2345
    e[2] = 0.5
    e[5] = -0.5

    w, method = mega_weights(ret, e, m=m, small_n_factor=small_n_factor)
    assert method == "markowitz_shrink"
    assert w[2] == 0.0
    assert w[5] == 0.0
    assert np.isclose(np.sum(np.abs(w)), 1.0, atol=1e-10)

    ret_all_zero = np.zeros((5, m + 1))
    e_all_zero = np.ones(5)
    w_all_zero, method_all_zero = mega_weights(ret_all_zero, e_all_zero, m=m, small_n_factor=small_n_factor)
    assert method_all_zero == "empty"
    assert np.all(w_all_zero == 0.0)

    ret_pair = np.zeros((2, m + 1))
    ret_pair[0] = rng.standard_normal(m + 1)
    ret_pair[1] = 0.0
    e_pair = np.array([2.5, 1.0])
    w_pair, method_pair = mega_weights(ret_pair, e_pair, m=m, small_n_factor=small_n_factor)
    assert method_pair == "single"
    assert w_pair[0] == 1.0
    assert w_pair[1] == 0.0


def test_single_and_empty():
    m = 250
    small_n_factor = 2

    rng = np.random.default_rng(42)

    ret_single_pos = rng.standard_normal((1, m + 1))
    e_pos = np.array([0.75])
    w_pos, method_pos = mega_weights(ret_single_pos, e_pos, m=m, small_n_factor=small_n_factor)
    assert method_pos == "single"
    assert np.array_equal(w_pos, np.array([1.0]))

    ret_single_neg = rng.standard_normal((1, m + 1))
    e_neg = np.array([-0.42])
    w_neg, method_neg = mega_weights(ret_single_neg, e_neg, m=m, small_n_factor=small_n_factor)
    assert method_neg == "single"
    assert np.array_equal(w_neg, np.array([-1.0]))

    ret_single_zero = rng.standard_normal((1, m + 1))
    e_zero = np.array([0.0])
    w_zero, method_zero = mega_weights(ret_single_zero, e_zero, m=m, small_n_factor=small_n_factor)
    assert method_zero == "single"
    assert np.array_equal(w_zero, np.array([0.0]))

    ret_empty = np.empty((0, m + 1))
    e_empty = np.empty(0)
    w_empty, method_empty = mega_weights(ret_empty, e_empty, m=m, small_n_factor=small_n_factor)
    assert method_empty == "empty"
    assert len(w_empty) == 0
