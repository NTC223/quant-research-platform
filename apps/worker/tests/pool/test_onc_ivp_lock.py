import numpy as np
import pytest

from app.pool.onc import cluster_stats, ivp_weights


def _returns() -> np.ndarray:
    rng = np.random.default_rng(7)
    t = 500
    f = rng.normal(size=t)
    a = 0.010 + 0.8 * f + 0.3 * rng.normal(size=t)
    b = 0.004 + 0.2 * f + 1.5 * rng.normal(size=t)
    c = 0.006 - 0.5 * f + 0.7 * rng.normal(size=t)
    d = 0.002 + rng.normal(size=t)
    return np.column_stack([a, b, c, d])


def _sr(s: np.ndarray) -> float:
    return float(np.mean(s) / np.std(s, ddof=1))


def test_cluster_weights_are_ivp():
    r = _returns()
    clusters = [[0, 1, 2], [3]]
    cov = np.cov(r[:, [0, 1, 2]], rowvar=False)

    w_ivp = (1.0 / np.diag(cov)) / np.sum(1.0 / np.diag(cov))
    assert ivp_weights(cov) == pytest.approx(w_ivp, abs=1e-12)

    v_ivp = float(np.var([_sr(r[:, [0, 1, 2]] @ w_ivp), _sr(r[:, 3])], ddof=1))
    assert cluster_stats(r, clusters).v == pytest.approx(v_ivp, abs=1e-12)

    inv = np.linalg.inv(cov)
    w_mv = inv @ np.ones(3) / (np.ones(3) @ inv @ np.ones(3))
    v_mv = float(np.var([_sr(r[:, [0, 1, 2]] @ w_mv), _sr(r[:, 3])], ddof=1))
    assert abs(v_mv - v_ivp) > 1e-6
