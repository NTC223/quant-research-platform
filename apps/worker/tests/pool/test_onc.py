from __future__ import annotations

import time
import numpy as np
import pytest
from scipy.linalg import block_diag
from sklearn.utils import check_random_state

from app.pool.onc import (
    ONC_N_INIT,
    ONC_SEED,
    ONC_VERSION,
    ClusterStats,
    cluster_stats,
    ivp_weights,
    onc_clusters,
    t_stat,
)


def cov2corr(cov: np.ndarray) -> np.ndarray:
    std = np.sqrt(np.diag(cov))
    corr = cov / np.outer(std, std)
    corr[corr < -1.0] = -1.0
    corr[corr > 1.0] = 1.0
    return corr


def get_cov_sub(n_obs: int, n_cols: int, sigma: float, random_state=None) -> np.ndarray:
    rng = check_random_state(random_state)
    if n_cols == 1:
        return np.ones((1, 1))
    ar0 = rng.normal(size=(n_obs, 1))
    ar0 = np.repeat(ar0, n_cols, axis=1)
    ar0 += rng.normal(scale=sigma, size=ar0.shape)
    return np.cov(ar0, rowvar=False)


def get_rnd_block_cov(
    n_cols: int,
    n_blocks: int,
    min_block_size: int = 2,
    sigma: float = 1.0,
    random_state=None,
) -> np.ndarray:
    rng = check_random_state(random_state)
    parts = rng.choice(range(1, n_cols - (min_block_size - 1) * n_blocks), n_blocks - 1, replace=False)
    parts.sort()
    parts = np.append(parts, n_cols - (min_block_size - 1) * n_blocks)
    parts = np.append(parts[0], np.diff(parts)) - 1 + min_block_size
    cov = None
    for n_cols_ in parts:
        cov_ = get_cov_sub(int(max(n_cols_ * (n_cols_ + 1) / 2.0, 100)), n_cols_, sigma, random_state=rng)
        if cov is None:
            cov = cov_.copy()
        else:
            cov = block_diag(cov, cov_)
    return cov


def random_block_corr(
    n_cols: int,
    n_blocks: int,
    *,
    seed: int,
    min_block_size: int = 2,
) -> np.ndarray:
    rng = check_random_state(seed)
    cov0 = get_rnd_block_cov(n_cols, n_blocks, min_block_size=min_block_size, sigma=0.5, random_state=rng)
    cov1 = get_rnd_block_cov(n_cols, 1, min_block_size=min_block_size, sigma=1.0, random_state=rng)
    cov0 += cov1
    return cov2corr(cov0)


def test_constants():
    assert ONC_VERSION == "ldp-lewis-2019/1"
    assert ONC_SEED == 20191101
    assert ONC_N_INIT == 10


def test_t_stat_zero_std():
    assert t_stat(np.array([0.7, 0.7])) == pytest.approx(0.7 / 1e-12)
    assert t_stat(np.array([0.0, 0.0])) == 0.0
    assert t_stat(np.array([0.5])) == pytest.approx(0.5 / 1e-12)
    assert t_stat(np.array([-0.5])) == pytest.approx(-0.5 / 1e-12)


def test_t_stat_empty():
    assert t_stat(np.array([])) == 0.0


def test_t_stat_normal():
    s = np.array([1.0, 2.0, 3.0])
    expected = 2.0 / np.std(s, ddof=0)
    assert t_stat(s) == pytest.approx(expected)


def test_single_trial_one_cluster():
    assert onc_clusters(np.array([[1.0]])) == [[0]]


def test_identical_trials_one_cluster():
    assert onc_clusters(np.ones((5, 5))) == [[0, 1, 2, 3, 4]]


def test_two_distinct_rows_repeated_gives_two_clusters():
    corr = np.kron(np.eye(2), np.ones((2, 2)))
    assert onc_clusters(corr) == [[0, 1], [2, 3]]


def test_two_trials_two_clusters():
    assert onc_clusters(np.array([[1.0, 0.3], [0.3, 1.0]])) == [[0], [1]]


def test_symmetric_blocks_no_nan_and_found():
    corr = np.kron(np.eye(2), np.full((2, 2), 0.9))
    np.fill_diagonal(corr, 1.0)
    assert onc_clusters(corr) == [[0, 1], [2, 3]]


def test_deterministic():
    c = random_block_corr(30, 5, seed=3)
    assert onc_clusters(c) == onc_clusters(c)


@pytest.mark.parametrize("n_cols,n_blocks", [(20, 3), (40, 6), (40, 10)])
def test_recovers_block_count(n_cols, n_blocks):
    hits = sum(len(onc_clusters(random_block_corr(n_cols, n_blocks, seed=s))) == n_blocks for s in range(10))
    assert hits >= 8


def test_n80_under_30s():
    c = random_block_corr(80, 10, seed=42)
    t0 = time.perf_counter()
    res = onc_clusters(c)
    dur = time.perf_counter() - t0
    assert dur < 30.0
    assert len(res) == 10


def test_cluster_ordering():
    corr = np.eye(5)
    clusters = onc_clusters(corr)
    for c in clusters:
        assert c == sorted(c)
    mins = [c[0] for c in clusters]
    assert mins == sorted(mins)


def test_ivp_weights_positive_and_sum_one():
    w = ivp_weights(np.array([[1.0, 1.98], [1.98, 4.0]]))
    assert w == pytest.approx([0.8, 0.2]) and (w > 0).all()


def test_cluster_stats_single_cluster_v_zero():
    r = np.random.default_rng(0).normal(0, 0.01, (300, 3))
    assert cluster_stats(r, [[0, 1, 2]]) == ClusterStats(k=1, v=0.0, cluster_sizes=[3])


def test_cluster_stats_identical_series_finite():
    base = np.random.default_rng(1).normal(0.001, 0.01, 300)
    r = np.column_stack([base, base, 2 * base, np.random.default_rng(2).normal(0, 0.01, 300)])
    st = cluster_stats(r, [[0, 1, 2], [3]])
    assert st.k == 2 and np.isfinite(st.v) and st.cluster_sizes == [3, 1]


def test_cluster_stats_matches_manual_two_clusters():
    rng = np.random.default_rng(4)
    a = rng.normal(0.002, 0.01, 500)
    b = rng.normal(-0.001, 0.01, 500)
    st = cluster_stats(np.column_stack([a, b]), [[0], [1]])
    sr = [a.mean() / a.std(ddof=1), b.mean() / b.std(ddof=1)]
    assert st.v == pytest.approx(np.var(sr, ddof=1))


def test_ivp_weights_single_dim():
    w = ivp_weights(np.array([[2.5]]))
    assert np.allclose(w, [1.0])
    w0 = ivp_weights(np.cov(np.array([1.0, 2.0, 3.0])))
    assert np.allclose(w0, [1.0])


def test_cluster_stats_zero_variance_gives_zero_sr():
    r = np.column_stack([np.zeros(200), np.random.default_rng(5).normal(0.001, 0.01, 200)])
    st = cluster_stats(r, [[0], [1]])
    sr_1 = float(np.mean(r[:, 1]) / np.std(r[:, 1], ddof=1))
    assert st.k == 2 and st.v == pytest.approx(np.var([0.0, sr_1], ddof=1)) and st.cluster_sizes == [1, 1]

