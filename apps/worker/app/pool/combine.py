from typing import Tuple

import numpy as np
from sklearn.covariance import LedoitWolf


def s2_weights(ret: np.ndarray, e: np.ndarray) -> np.ndarray:
    ret = np.asarray(ret, dtype=float)
    e = np.asarray(e, dtype=float).flatten()

    s = np.std(ret, axis=1, ddof=1)

    x = ret - np.mean(ret, axis=1, keepdims=True)
    y = x / s[:, None]
    y = y[:, :-1]

    y = y - np.mean(y, axis=0, keepdims=True)
    y = y[:, :-1]

    er = (e / s)[:, None]
    w = y.T @ er
    w = np.linalg.lstsq(y.T @ y, w, rcond=None)[0]
    w = er - y @ w

    w = w.flatten() / s
    abs_sum = np.sum(np.abs(w))
    if abs_sum > 0:
        w = w / abs_sum
    return w


def markowitz_shrink_weights(ret: np.ndarray, e: np.ndarray) -> np.ndarray:
    ret = np.asarray(ret, dtype=float)
    e = np.asarray(e, dtype=float).flatten()

    lw = LedoitWolf().fit(ret.T)
    cov = lw.covariance_
    try:
        w = np.linalg.solve(cov, e)
    except np.linalg.LinAlgError:
        w = np.linalg.lstsq(cov, e, rcond=None)[0]

    abs_sum = np.sum(np.abs(w))
    if abs_sum > 0:
        w = w / abs_sum
    return w


def mega_weights(
    ret: np.ndarray,
    e: np.ndarray,
    *,
    m: int,
    small_n_factor: int,
) -> Tuple[np.ndarray, str]:
    ret = np.asarray(ret, dtype=float)
    e = np.asarray(e, dtype=float).flatten()

    n = len(e)
    if n == 0 or ret.shape[0] == 0:
        return np.zeros(0, dtype=float), "empty"

    if ret.shape[1] < 2:
        return np.zeros(n, dtype=float), "empty"

    sigmas = np.std(ret, axis=1, ddof=1)
    valid_mask = (sigmas > 1e-12) & ~np.isnan(sigmas)
    eff_indices = np.where(valid_mask)[0]
    n_eff = len(eff_indices)

    w = np.zeros(n, dtype=float)

    if n_eff == 0:
        return w, "empty"

    if n_eff == 1:
        idx = eff_indices[0]
        sign_val = float(np.sign(e[idx]))
        w[idx] = sign_val
        abs_sum = np.sum(np.abs(w))
        if abs_sum > 0:
            w = w / abs_sum
        return w, "single"

    ret_eff = ret[eff_indices]
    e_eff = e[eff_indices]

    threshold = small_n_factor * m
    if n_eff > threshold:
        method = "s2_regression"
        w_eff = s2_weights(ret_eff, e_eff)
    else:
        method = "markowitz_shrink"
        w_eff = markowitz_shrink_weights(ret_eff, e_eff)

    w[eff_indices] = w_eff
    abs_sum = np.sum(np.abs(w))
    if abs_sum > 0:
        w = w / abs_sum

    return w, method
