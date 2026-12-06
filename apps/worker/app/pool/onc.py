from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_samples

ONC_VERSION: str = "ldp-lewis-2019/1"
ONC_SEED: int = 20191101
ONC_N_INIT: int = 10


def t_stat(s: np.ndarray, tol: float = 1e-12) -> float:
    arr = np.asarray(s, dtype=float)
    if arr.size == 0:
        return 0.0
    mean_val = float(np.mean(arr))
    std_val = float(np.std(arr, ddof=0))
    if std_val <= tol:
        if abs(mean_val) <= tol:
            return 0.0
        return float(mean_val / tol)
    return float(mean_val / std_val)


def _distinct_row_groups(dist: np.ndarray, tol: float = 1e-12) -> list[list[int]]:
    groups: list[list[int]] = []
    reps: list[int] = []
    n = dist.shape[0]
    for i in range(n):
        matched = False
        for g_idx, rep in enumerate(reps):
            if np.max(np.abs(dist[i] - dist[rep])) <= tol:
                groups[g_idx].append(i)
                matched = True
                break
        if not matched:
            reps.append(i)
            groups.append([i])
    return groups


def _cluster_kmeans_base(
    sub_nodes: list[int],
    sub_dist: np.ndarray,
    m_distinct: int,
    rng: np.random.RandomState,
    n_init: int,
) -> tuple[list[list[int]], np.ndarray]:
    n_sub = len(sub_nodes)
    max_k = min(n_sub - 1, m_distinct)

    best_q: float | None = None
    best_labels: np.ndarray | None = None
    best_silh: np.ndarray | None = None

    for _ in range(n_init):
        for k in range(2, max_k + 1):
            km = KMeans(n_clusters=k, n_init=1, random_state=rng)
            km.fit(sub_dist)
            u_labels = np.unique(km.labels_)
            if len(u_labels) < 2:
                continue
            silh_ = silhouette_samples(sub_dist, km.labels_)
            q = t_stat(silh_)
            if best_q is None or q > best_q:
                best_q = q
                best_labels = km.labels_
                best_silh = silh_

    if best_labels is None:
        groups = _distinct_row_groups(sub_dist)
        clstrs = [[sub_nodes[i] for i in g] for g in groups]
        return clstrs, np.zeros(n_sub)

    clstrs = []
    for lbl in np.unique(best_labels):
        members = [sub_nodes[i] for i in np.where(best_labels == lbl)[0]]
        clstrs.append(members)
    return clstrs, best_silh


def _evaluate_redo(
    sub_nodes: list[int],
    sub_dist: np.ndarray,
    clstrs_new: list[list[int]],
    clstrs2: list[list[int]],
    mean_redo_tstat: float,
    default_clstrs: list[list[int]],
    default_silh: np.ndarray,
) -> tuple[list[list[int]], np.ndarray]:
    n_sub = len(sub_nodes)
    if 2 <= len(clstrs_new) <= n_sub - 1:
        labels_new = np.zeros(n_sub, dtype=int)
        for idx, c in enumerate(clstrs_new):
            for x in c:
                labels_new[sub_nodes.index(x)] = idx
        silh_new = silhouette_samples(sub_dist, labels_new)
        new_redo_stats = [t_stat(silh_new[[sub_nodes.index(x) for x in c]]) for c in clstrs2]
        new_redo_mean = float(np.mean(new_redo_stats))

        if new_redo_mean > mean_redo_tstat:
            return clstrs_new, silh_new

    return default_clstrs, default_silh


def _cluster_onc_recursive(
    sub_nodes: list[int],
    dist: np.ndarray,
    rng: np.random.RandomState,
    n_init: int,
) -> tuple[list[list[int]], np.ndarray]:
    n_sub = len(sub_nodes)
    if n_sub <= 1:
        return [sub_nodes], np.zeros(n_sub)

    sub_dist = dist[np.ix_(sub_nodes, sub_nodes)]
    groups = _distinct_row_groups(sub_dist)
    m_distinct = len(groups)

    if m_distinct == 1:
        return [sub_nodes], np.zeros(n_sub)

    if m_distinct == 2:
        clstrs = [[sub_nodes[i] for i in g] for g in groups]
        if n_sub > 2:
            labels = np.zeros(n_sub, dtype=int)
            for g_idx, g in enumerate(groups):
                labels[g] = g_idx
            silh = silhouette_samples(sub_dist, labels)
        else:
            silh = np.zeros(n_sub)
        return clstrs, silh

    clstrs, silh = _cluster_kmeans_base(sub_nodes, sub_dist, m_distinct, rng, n_init)

    cluster_tstats = [t_stat(silh[[sub_nodes.index(x) for x in c]]) for c in clstrs]
    tstat_mean = float(np.mean(cluster_tstats))
    redo_clusters = [i for i, stat in enumerate(cluster_tstats) if stat < tstat_mean]

    if len(redo_clusters) <= 2:
        return clstrs, silh

    keys_redo: list[int] = []
    for i in redo_clusters:
        keys_redo.extend(clstrs[i])

    mean_redo_tstat = float(np.mean([cluster_tstats[i] for i in redo_clusters]))

    clstrs2, _ = _cluster_onc_recursive(keys_redo, dist, rng, n_init)

    unchanged_clusters = [clstrs[i] for i in range(len(clstrs)) if i not in redo_clusters]
    clstrs_new = unchanged_clusters + clstrs2

    return _evaluate_redo(
        sub_nodes, sub_dist, clstrs_new, clstrs2, mean_redo_tstat, clstrs, silh
    )


def onc_clusters(
    corr: np.ndarray,
    *,
    n_init: int = ONC_N_INIT,
    seed: int = ONC_SEED,
) -> list[list[int]]:
    corr_arr = np.asarray(corr, dtype=float)
    n = corr_arr.shape[0]
    if n == 0:
        return []
    if n == 1:
        return [[0]]

    corr_clean = np.nan_to_num(corr_arr, nan=0.0)
    corr_clean = np.clip(corr_clean, -1.0, 1.0)
    np.fill_diagonal(corr_clean, 1.0)

    dist = np.sqrt(np.maximum(0.0, (1.0 - corr_clean) / 2.0))
    np.fill_diagonal(dist, 0.0)

    rng = np.random.RandomState(seed)
    clusters, _ = _cluster_onc_recursive(list(range(n)), dist, rng, n_init)

    res = [sorted(c) for c in clusters]
    res.sort(key=lambda c: c[0])
    return res


@dataclass(frozen=True)
class ClusterStats:
    k: int
    v: float
    cluster_sizes: list[int]


def ivp_weights(cov: np.ndarray) -> np.ndarray:
    cov_arr = np.atleast_2d(np.asarray(cov, dtype=float))
    diag_var = np.diag(cov_arr)
    safe_diag = np.where(diag_var > 0.0, diag_var, np.nan)
    ivp = np.where(np.isnan(safe_diag), 0.0, 1.0 / safe_diag)
    total = np.sum(ivp)
    if total <= 0.0 or not np.isfinite(total):
        n = len(diag_var)
        return np.full(n, 1.0 / n if n > 0 else 1.0)
    return ivp / total


def cluster_stats(returns: np.ndarray, clusters: list[list[int]]) -> ClusterStats:
    k = len(clusters)
    cluster_sizes = [len(c) for c in clusters]
    if k <= 1:
        return ClusterStats(k=k, v=0.0, cluster_sizes=cluster_sizes)

    returns_arr = np.asarray(returns, dtype=float)
    sr_list: list[float] = []

    for c in clusters:
        if len(c) == 0:
            sr_list.append(0.0)
            continue
        if len(c) == 1:
            s_k = returns_arr[:, c[0]]
        else:
            sub_r = returns_arr[:, c]
            cov_k = np.cov(sub_r, rowvar=False)
            w_k = ivp_weights(cov_k)
            s_k = sub_r @ w_k

        mean_k = float(np.mean(s_k))
        std_k = float(np.std(s_k, ddof=1)) if len(s_k) > 1 else 0.0
        if std_k == 0.0 or not np.isfinite(std_k):
            sr_k = 0.0
        else:
            sr_k = float(mean_k / std_k)
        sr_list.append(sr_k)

    v = float(np.var(sr_list, ddof=1))
    if not np.isfinite(v) or v < 0.0:
        v = 0.0

    return ClusterStats(k=k, v=v, cluster_sizes=cluster_sizes)
