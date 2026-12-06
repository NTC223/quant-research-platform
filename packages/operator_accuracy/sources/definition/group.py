from __future__ import annotations

import math
from typing import Any

import numpy as np

from operator_accuracy.cases import OperatorCase
from operator_accuracy.panel import Panel


def compute_group_neutralize(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    g = panel.col("g")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        groups: dict[Any, list[int]] = {}
        for idx in date_indices:
            grp = g[idx]
            groups.setdefault(grp, []).append(idx)

        for grp, grp_indices in groups.items():
            valid_vals = [x[idx] for idx in grp_indices if not math.isnan(x[idx])]
            if not valid_vals:
                continue

            mean_val = sum(valid_vals) / len(valid_vals)
            for idx in grp_indices:
                val = x[idx]
                if not math.isnan(val):
                    out[idx] = val - mean_val
    return out


def compute_group_rank(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    g = panel.col("g")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        groups: dict[Any, list[int]] = {}
        for idx in date_indices:
            grp = g[idx]
            groups.setdefault(grp, []).append(idx)

        for grp, grp_indices in groups.items():
            valid: list[tuple[int, float]] = []
            for idx in grp_indices:
                val = x[idx]
                if not math.isnan(val):
                    valid.append((idx, val))

            n = len(valid)
            if n == 0:
                continue
            elif n == 1:
                out[valid[0][0]] = 0.5
            else:
                valid.sort(key=lambda item: item[1])
                i = 0
                while i < n:
                    j = i
                    while j < n and valid[j][1] == valid[i][1]:
                        j += 1
                    avg_rank = ((i + 1) + j) / 2.0
                    norm_rank = (avg_rank - 1.0) / (n - 1.0)
                    for k in range(i, j):
                        out[valid[k][0]] = norm_rank
                    i = j
    return out


def compute_group_scale(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    g = panel.col("g")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        groups: dict[Any, list[int]] = {}
        for idx in date_indices:
            grp = g[idx]
            groups.setdefault(grp, []).append(idx)

        for grp, grp_indices in groups.items():
            valid_vals = [x[idx] for idx in grp_indices if not math.isnan(x[idx])]
            if not valid_vals:
                continue

            min_val = min(valid_vals)
            max_val = max(valid_vals)
            if max_val == min_val:
                continue

            denom = max_val - min_val
            for idx in grp_indices:
                val = x[idx]
                if not math.isnan(val):
                    out[idx] = (val - min_val) / denom
    return out


def compute_group_zscore(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    g = panel.col("g")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        groups: dict[Any, list[int]] = {}
        for idx in date_indices:
            grp = g[idx]
            groups.setdefault(grp, []).append(idx)

        for grp, grp_indices in groups.items():
            valid_vals = [x[idx] for idx in grp_indices if not math.isnan(x[idx])]
            n = len(valid_vals)
            if n <= 1:
                continue

            mean_val = sum(valid_vals) / n
            var_val = sum((v - mean_val) ** 2 for v in valid_vals) / n
            std_val = math.sqrt(var_val)

            if std_val == 0.0:
                continue

            for idx in grp_indices:
                val = x[idx]
                if not math.isnan(val):
                    out[idx] = (val - mean_val) / std_val
    return out


def compute_group_mean(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    g = panel.col("g")
    weight_param = case.params.get("weight", 1)
    has_weight_col = weight_param == "y"
    w_col = panel.col("y") if has_weight_col else None

    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        groups: dict[Any, list[int]] = {}
        for idx in date_indices:
            grp = g[idx]
            groups.setdefault(grp, []).append(idx)

        for grp, grp_indices in groups.items():
            valid_pairs: list[tuple[float, float]] = []
            has_zero = False

            for idx in grp_indices:
                vx = x[idx]
                vw = 1.0 if not has_weight_col else w_col[idx]
                if not math.isnan(vx) and not math.isnan(vw):
                    if vx == 0.0:
                        has_zero = True
                    valid_pairs.append((vx, vw))

            if has_zero or not valid_pairs:
                grp_val = np.nan
            else:
                sum_w = sum(w for vx, w in valid_pairs)
                sum_w_over_x = sum(w / vx for vx, w in valid_pairs)
                if sum_w_over_x == 0.0:
                    grp_val = np.nan
                else:
                    grp_val = sum_w / sum_w_over_x

            for idx in grp_indices:
                if not math.isnan(x[idx]):
                    out[idx] = grp_val
    return out
