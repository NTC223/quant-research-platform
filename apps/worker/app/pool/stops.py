from __future__ import annotations

from dataclasses import dataclass
import numpy as np
from scipy.stats import norm


def tuw_limit(mu: float, sigma: float, z_alpha: float) -> float:
    if mu <= 0.0 or sigma <= 0.0:
        raise ValueError(f"mu and sigma must be positive, got mu={mu}, sigma={sigma}")
    return float((z_alpha * sigma / mu) ** 2)


def implied_tuw(pi: float, t: int, mu: float) -> float:
    if t <= 0 or mu <= 0.0:
        raise ValueError(f"t and mu must be positive, got t={t}, mu={mu}")
    return float(pi**2 / (mu**2 * t) - 2.0 * pi / mu + t)


def cusum_threshold(delta: float, arl0: float, m: int = 300, max_iter: int = 100) -> float:
    if delta <= 0.0 or arl0 <= 1.0:
        raise ValueError(f"delta > 0 and arl0 > 1 required, got delta={delta}, arl0={arl0}")

    mu_ell = -0.5 * (delta**2)
    sigma_ell = delta
    K = m + 1

    diff = np.arange(m)[None, :] - np.arange(m)[:, None]
    k_half_idx = np.arange(-m, m + 1) + 0.5
    k_int_idx = np.arange(m + 1)
    i_mat = np.eye(K)
    ones_vec = np.ones(K)

    c_pts = np.empty(K)
    c_pts[0] = 0.0

    def calc_arl(h_cand: float) -> float:
        w = h_cand / m
        c_pts[1:] = (np.arange(m) + 0.5) * w

        p_col0 = norm.cdf((-c_pts - mu_ell) / sigma_ell)

        cdfs_int = norm.cdf((k_int_idx * w - mu_ell) / sigma_ell)
        p_row0 = cdfs_int[1:] - cdfs_int[:-1]

        cdfs_half = norm.cdf((k_half_idx * w - mu_ell) / sigma_ell)
        p_sub = cdfs_half[diff + m] - cdfs_half[diff - 1 + m]

        P = np.empty((K, K))
        P[:, 0] = p_col0
        P[0, 1:] = p_row0
        P[1:, 1:] = p_sub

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

    for _ in range(max_iter):
        mid = 0.5 * (low + high)
        val = calc_arl(mid)
        if abs(val - arl0) / arl0 < 1e-4:
            return float(mid)
        if val < arl0:
            low = mid
        else:
            high = mid

    return float(mid)


def cusum_step(s_prev: float, x: float, delta: float) -> float:
    ell = -delta * (x - 0.5 * delta)
    return float(max(0.0, s_prev + ell))


def residual(r: np.ndarray, r_p: np.ndarray, beta: float) -> np.ndarray:
    return np.asarray(r, dtype=float) - beta * np.asarray(r_p, dtype=float)


@dataclass(frozen=True)
class StopParams:
    mu: float
    sigma: float
    tuw_alpha: float
    beta: float
    mu0: float
    sigma0: float
    delta: float
    h: float
    use_residual: bool


def freeze_stop_params(
    r_os: np.ndarray,
    r_p_os: np.ndarray | None,
    *,
    z_alpha: float,
    arl0: float,
    n_pool: int,
    min_n: int,
) -> StopParams | None:
    r_arr = np.asarray(r_os, dtype=float)
    if len(r_arr) < 2:
        return None

    mu = float(np.mean(r_arr))
    sigma = float(np.std(r_arr, ddof=1))

    if mu <= 0.0 or sigma <= 0.0 or np.isnan(mu) or np.isnan(sigma):
        return None

    tuw = tuw_limit(mu, sigma, z_alpha)

    if n_pool < min_n or r_p_os is None:
        beta = 0.0
        use_residual = False
        u = r_arr
    else:
        r_p_arr = np.asarray(r_p_os, dtype=float)
        if len(r_p_arr) != len(r_arr) or len(r_p_arr) < 2:
            beta = 0.0
            use_residual = False
            u = r_arr
        else:
            var_p = float(np.var(r_p_arr, ddof=1))
            if var_p <= 0.0 or np.isnan(var_p):
                beta = 0.0
                use_residual = False
                u = r_arr
            else:
                cov_mat = np.cov(r_arr, r_p_arr, ddof=1)
                beta = float(cov_mat[0, 1] / var_p)
                u_cand = residual(r_arr, r_p_arr, beta)
                mu_cand = float(np.mean(u_cand))
                sigma_cand = float(np.std(u_cand, ddof=1))

                if mu_cand <= 0.0 or sigma_cand <= 0.0 or np.isnan(mu_cand) or np.isnan(sigma_cand):
                    use_residual = False
                    u = r_arr
                else:
                    use_residual = True
                    u = u_cand

    if use_residual:
        mu0 = float(np.mean(u))
        sigma0 = float(np.std(u, ddof=1))
    else:
        mu0 = mu
        sigma0 = sigma

    if sigma0 <= 0.0 or np.isnan(sigma0) or mu0 <= 0.0 or np.isnan(mu0):
        return None

    delta = float(mu0 / sigma0)
    h = cusum_threshold(delta, arl0)

    return StopParams(
        mu=mu,
        sigma=sigma,
        tuw_alpha=tuw,
        beta=beta,
        mu0=mu0,
        sigma0=sigma0,
        delta=delta,
        h=h,
        use_residual=use_residual,
    )
