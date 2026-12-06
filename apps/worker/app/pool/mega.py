from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Callable

import numpy as np

from app.pool.sharpe_stats import Moments, daily_moments, psr

_compute_moments = daily_moments
_compute_psr = psr


def normalize_holdings(h: dict[str, float]) -> dict[str, float]:
    gross = sum(abs(v) for v in h.values())
    if gross == 0.0:
        return {k: 0.0 for k in h}
    return {k: v / gross for k, v in h.items()}


def combine_positions(
    weights: dict[int, float],
    holdings: dict[int, dict[str, float]],
    *,
    book: float,
    bound: float,
) -> dict[str, float]:
    t: dict[str, float] = {}
    for alpha_id, w in weights.items():
        if w == 0.0:
            continue
        h = holdings.get(alpha_id)
        if not h:
            continue
        p = normalize_holdings(h)
        for sym, p_val in p.items():
            t[sym] = t.get(sym, 0.0) + book * w * p_val

    gross = sum(abs(v) for v in t.values())
    if gross == 0.0 or bound <= 0.0:
        return t

    cap = bound * gross
    result: dict[str, float] = {}
    for sym, val in t.items():
        if val > cap:
            result[sym] = cap
        elif val < -cap:
            result[sym] = -cap
        else:
            result[sym] = val
    return result


def corr_on_common_days(x: np.ndarray, present: np.ndarray, min_overlap: int = 2) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    m = np.asarray(present, dtype=float)
    x = x * m
    n = m @ m.T
    sx = x @ m.T
    sxx = (x * x) @ m.T
    sxy = x @ x.T
    with np.errstate(divide="ignore", invalid="ignore"):
        cov = sxy - sx * sx.T / n
        var_i = sxx - sx * sx / n
        var_j = var_i.T
        c = cov / np.sqrt(var_i * var_j)
    ok = (n >= min_overlap) & (var_i > 1e-24) & (var_j > 1e-24)
    return np.where(ok, c, 0.0)


def orders(target: dict[str, float], prev: dict[str, float]) -> dict[str, float]:
    result: dict[str, float] = {}
    for k in set(target) | set(prev):
        diff = target.get(k, 0.0) - prev.get(k, 0.0)
        if abs(diff) > 1e-12:
            result[k] = diff
    return result


def beta_cov(r: np.ndarray, r_p: np.ndarray) -> float:
    r_arr = np.asarray(r, dtype=float)
    rp_arr = np.asarray(r_p, dtype=float)
    if len(r_arr) < 2 or len(rp_arr) < 2:
        return 0.0
    var_p = float(np.var(rp_arr, ddof=1))
    if var_p < 1e-12:
        return 0.0
    cov = float(np.cov(r_arr, rp_arr, ddof=1)[0, 1])
    return float(cov / var_p)


def marginal_psr(
    r: np.ndarray,
    r_p: np.ndarray,
    *,
    moments_fn: Callable[[np.ndarray], Any] | None = None,
) -> float:
    beta = beta_cov(r, r_p)
    u = np.asarray(r, dtype=float) - beta * np.asarray(r_p, dtype=float)

    if moments_fn is not None:
        m = moments_fn(u)
    else:
        m = daily_moments(u)

    if m is None:
        return 0.0

    if hasattr(m, "sr"):
        sr_val, sk_val, kt_val, n_val = m.sr, m.skew, m.kurt, m.n
    else:
        sr_val, sk_val, kt_val, n_val = m[0], m[1], m[2], m[3]

    return float(psr(sr_val, 0.0, n_val, sk_val, kt_val))


def incremental_ir(r: np.ndarray, r_p_minus: np.ndarray) -> float | None:
    r_arr = np.asarray(r, dtype=float)
    rp_arr = np.asarray(r_p_minus, dtype=float)
    if len(r_arr) < 2 or len(rp_arr) < 2:
        return None

    std_r = float(np.std(r_arr, ddof=1))
    if std_r == 0.0 or math.isnan(std_r):
        return None

    std_p = float(np.std(rp_arr, ddof=1))
    if std_p == 0.0 or math.isnan(std_p):
        return float(np.mean(r_arr) / std_r)

    cov = float(np.cov(r_arr, rp_arr, ddof=1)[0, 1])
    denom_rho = std_r * std_p
    rho = cov / denom_rho

    if abs(rho) >= 1.0 or abs(abs(rho) - 1.0) < 1e-12 or 1.0 - rho**2 <= 0.0:
        return None

    sr_i = float(np.mean(r_arr) / std_r)
    sr_p = float(np.mean(rp_arr) / std_p)
    return float((sr_i - rho * sr_p) / math.sqrt(1.0 - rho**2))


def p_minus_i(
    r_p: np.ndarray,
    r_i: np.ndarray,
    w_prev: np.ndarray | float,
) -> np.ndarray:
    rp_arr = np.asarray(r_p, dtype=float)
    ri_arr = np.asarray(r_i, dtype=float)
    w_arr = np.asarray(w_prev, dtype=float)

    denom = 1.0 - np.abs(w_arr)
    numer = rp_arr - w_arr * ri_arr

    if denom.ndim == 0:
        if denom < 1e-9:
            return np.zeros_like(rp_arr, dtype=float)
        return numer / denom

    result = np.zeros_like(rp_arr, dtype=float)
    valid = denom >= 1e-9
    result[valid] = numer[valid] / denom[valid]
    return result
