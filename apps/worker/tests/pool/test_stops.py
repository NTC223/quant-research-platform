import math
import numpy as np
import pytest
from scipy.stats import norm

from app.pool.stops import (
    StopParams,
    cusum_step,
    cusum_threshold,
    freeze_stop_params,
    implied_tuw,
    residual,
    tuw_limit,
)


def test_tuw_limit_l4_answers() -> None:
    mu_1 = 10e6 / 12.0
    sigma_1 = 10e6 / math.sqrt(12.0)
    z = float(norm.ppf(0.05))

    limit_1 = tuw_limit(mu_1, sigma_1, z)
    assert pytest.approx(limit_1 / 12.0, abs=1e-3) == 2.706

    mu_2 = 15e6 / 12.0
    limit_2 = tuw_limit(mu_2, sigma_1, z)
    assert pytest.approx(limit_2 / 12.0, abs=1e-3) == 1.2025


def test_implied_tuw_l4_answer() -> None:
    pi = -5e6
    t = 24
    mu = 10e6 / 12.0
    assert pytest.approx(implied_tuw(pi, t, mu), abs=1e-9) == 37.5


def test_cusum_step() -> None:
    delta = 0.3
    s = cusum_step(0.0, delta, delta)
    assert s == 0.0

    s = cusum_step(1.0, delta, delta)
    assert pytest.approx(s, abs=1e-9) == 1.0 - 0.045

    s = cusum_step(1.0, 0.0, delta)
    assert pytest.approx(s, abs=1e-9) == 1.0 + 0.045


def test_residual() -> None:
    r = np.array([0.02, -0.01, 0.03])
    r_p = np.array([0.01, -0.005, 0.015])
    beta = 2.0
    res = residual(r, r_p, beta)
    np.testing.assert_allclose(res, [0.0, 0.0, 0.0], atol=1e-12)


def test_cusum_arl_monte_carlo() -> None:
    delta = 0.3
    arl0 = 500.0
    h = cusum_threshold(delta, arl0)

    rng = np.random.default_rng(20261020)
    n_sims = 2000
    run_lengths = []
    for _ in range(n_sims):
        s = 0.0
        steps = 0
        while s < h:
            x = float(rng.normal(delta, 1.0))
            s = cusum_step(s, x, delta)
            steps += 1
            if steps > 10000:
                break
        run_lengths.append(steps)

    mean_arl = float(np.mean(run_lengths))
    assert 450.0 <= mean_arl <= 550.0, f"Expected ARL in [450, 550], got {mean_arl}"


def test_cusum_alarms_on_dead_alpha() -> None:
    delta = 0.3
    arl0 = 4910.0
    h = cusum_threshold(delta, arl0)

    rng = np.random.default_rng(20261020)
    n_sims = 500
    alarmed = 0
    for _ in range(n_sims):
        s = 0.0
        for _step in range(1, 3001):
            x = float(rng.normal(0.0, 1.0))
            s = cusum_step(s, x, delta)
            if s >= h:
                alarmed += 1
                break

    alarm_rate = alarmed / n_sims
    assert alarm_rate >= 0.95, f"Expected alarm rate >= 0.95, got {alarm_rate}"


def test_freeze_rejects_nonpositive_mu() -> None:
    z_alpha = float(norm.ppf(0.05))
    arl0 = 4910.0

    assert freeze_stop_params(np.array([]), None, z_alpha=z_alpha, arl0=arl0, n_pool=15, min_n=10) is None

    assert freeze_stop_params(np.array([0.01]), None, z_alpha=z_alpha, arl0=arl0, n_pool=15, min_n=10) is None

    r_neg = np.array([-0.01, -0.02, 0.005, -0.01])
    assert freeze_stop_params(r_neg, None, z_alpha=z_alpha, arl0=arl0, n_pool=15, min_n=10) is None

    r_zero = np.array([-0.01, 0.01, -0.01, 0.01])
    assert freeze_stop_params(r_zero, None, z_alpha=z_alpha, arl0=arl0, n_pool=15, min_n=10) is None

    r_flat = np.array([0.01, 0.01, 0.01, 0.01])
    assert freeze_stop_params(r_flat, None, z_alpha=z_alpha, arl0=arl0, n_pool=15, min_n=10) is None


def test_freeze_small_pool_beta_zero() -> None:
    z_alpha = float(norm.ppf(0.05))
    arl0 = 4910.0
    rng = np.random.default_rng(42)
    r_os = rng.normal(0.001, 0.01, size=250)
    r_p_os = rng.normal(0.0005, 0.01, size=250)

    params_small = freeze_stop_params(
        r_os, r_p_os, z_alpha=z_alpha, arl0=arl0, n_pool=5, min_n=10
    )
    assert params_small is not None
    assert params_small.beta == 0.0
    assert params_small.use_residual is False
    assert params_small.mu0 == pytest.approx(params_small.mu)
    assert params_small.sigma0 == pytest.approx(params_small.sigma)

    params_none_p = freeze_stop_params(
        r_os, None, z_alpha=z_alpha, arl0=arl0, n_pool=20, min_n=10
    )
    assert params_none_p is not None
    assert params_none_p.beta == 0.0
    assert params_none_p.use_residual is False


def test_freeze_degenerate_or_mismatched_r_p() -> None:
    z_alpha = float(norm.ppf(0.05))
    arl0 = 4910.0
    rng = np.random.default_rng(42)
    r_os = rng.normal(0.001, 0.01, size=250)

    params_empty_p = freeze_stop_params(
        r_os, np.array([]), z_alpha=z_alpha, arl0=arl0, n_pool=20, min_n=10
    )
    assert params_empty_p is not None
    assert params_empty_p.beta == 0.0
    assert params_empty_p.use_residual is False
    assert params_empty_p.mu0 == pytest.approx(params_empty_p.mu)
    assert params_empty_p.sigma0 == pytest.approx(params_empty_p.sigma)

    params_single_p = freeze_stop_params(
        r_os, np.array([0.01]), z_alpha=z_alpha, arl0=arl0, n_pool=20, min_n=10
    )
    assert params_single_p is not None
    assert params_single_p.beta == 0.0
    assert params_single_p.use_residual is False

    params_mismatch = freeze_stop_params(
        r_os, rng.normal(0.001, 0.01, size=100), z_alpha=z_alpha, arl0=arl0, n_pool=20, min_n=10
    )
    assert params_mismatch is not None
    assert params_mismatch.beta == 0.0
    assert params_mismatch.use_residual is False

    r_p_flat = np.full_like(r_os, 0.005)
    params_flat_p = freeze_stop_params(
        r_os, r_p_flat, z_alpha=z_alpha, arl0=arl0, n_pool=20, min_n=10
    )
    assert params_flat_p is not None
    assert params_flat_p.beta == 0.0
    assert params_flat_p.use_residual is False
    assert params_flat_p.mu0 == pytest.approx(params_flat_p.mu)
    assert params_flat_p.sigma0 == pytest.approx(params_flat_p.sigma)


def test_freeze_falls_back_to_raw_when_residual_mean_le_0() -> None:
    z_alpha = float(norm.ppf(0.05))
    arl0 = 4910.0

    rng = np.random.default_rng(100)
    r_p_os = rng.normal(0.01, 0.005, size=250)
    r_os = r_p_os - 0.005

    params = freeze_stop_params(
        r_os, r_p_os, z_alpha=z_alpha, arl0=arl0, n_pool=20, min_n=10
    )
    assert params is not None
    assert params.use_residual is False
    assert params.mu0 == pytest.approx(params.mu)
    assert params.sigma0 == pytest.approx(params.sigma)
    assert params.delta == pytest.approx(params.mu / params.sigma)


def test_freeze_success_with_residual() -> None:
    z_alpha = float(norm.ppf(0.05))
    arl0 = 4910.0

    rng = np.random.default_rng(200)
    r_p_os = rng.normal(0.0005, 0.01, size=250)
    noise = rng.normal(0.001, 0.005, size=250)
    r_os = 0.5 * r_p_os + noise

    params = freeze_stop_params(
        r_os, r_p_os, z_alpha=z_alpha, arl0=arl0, n_pool=20, min_n=10
    )
    assert params is not None
    assert params.use_residual is True
    assert pytest.approx(params.beta, abs=0.1) == 0.5
    assert params.mu0 > 0.0
    assert params.sigma0 > 0.0
    assert params.delta == pytest.approx(params.mu0 / params.sigma0)
    assert params.h > 0.0


def _reference_markov_h(delta: float, arl0: float, m: int = 2000) -> float:
    mu_ell = -0.5 * (delta**2)
    sigma_ell = delta
    K = m + 1
    i_mat = np.eye(K)
    ones_vec = np.ones(K)
    edges_k = np.arange(m + 1)

    def calc_arl(h_cand: float) -> float:
        w = h_cand / m
        c = np.empty(K)
        c[0] = 0.0
        c[1:] = (np.arange(m) + 0.5) * w

        P = np.empty((K, K))
        P[:, 0] = norm.cdf((0.0 - c - mu_ell) / sigma_ell)
        edges = edges_k * w
        cdfs = norm.cdf((edges[None, :] - c[:, None] - mu_ell) / sigma_ell)
        P[:, 1:] = cdfs[:, 1:] - cdfs[:, :-1]

        try:
            tau = np.linalg.solve(i_mat - P, ones_vec)
            val = float(tau[0])
            if val <= 0.0 or np.isnan(val) or np.isinf(val):
                return float("inf")
            return val
        except np.linalg.LinAlgError:
            return float("inf")

    low = 1e-4
    high = max(20.0, 10.0 * delta)
    while calc_arl(high) < arl0:
        high *= 2.0

    for _ in range(60):
        mid = 0.5 * (low + high)
        val = calc_arl(mid)
        if abs(val - arl0) / arl0 < 1e-4:
            return float(mid)
        if val < arl0:
            low = mid
        else:
            high = mid
    return float(mid)


def test_h_matches_fine_markov_reference() -> None:
    delta = 0.3
    arl0 = 4910.0
    h_ref = _reference_markov_h(delta, arl0, m=2000)
    h_tested = cusum_threshold(delta, arl0)
    rel_err = abs(h_tested / h_ref - 1.0)
    assert rel_err < 5e-4, f"Relative error {rel_err:.6e} >= 5e-4 (h_tested={h_tested}, h_ref={h_ref})"


def test_h_monotone_in_arl0() -> None:
    delta = 0.3
    h_500 = cusum_threshold(delta, 500.0)
    h_2000 = cusum_threshold(delta, 2000.0)
    h_4910 = cusum_threshold(delta, 4910.0)
    h_10000 = cusum_threshold(delta, 10000.0)
    assert h_500 < h_2000 < h_4910 < h_10000

