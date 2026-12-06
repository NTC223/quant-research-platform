from __future__ import annotations

import math
from typing import Any

import numpy as np
import scipy.stats

from operator_accuracy.cases import OperatorCase
from operator_accuracy.panel import Panel


def compute_densify(panel: Panel, case: OperatorCase) -> np.ndarray:
    g = panel.col("g")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        seen: dict[Any, float] = {}
        for idx in date_indices:
            val = g[idx]
            if val is not None and not (isinstance(val, float) and math.isnan(val)):
                if val not in seen:
                    seen[val] = float(len(seen))

        for idx in date_indices:
            val = g[idx]
            if val is not None and not (isinstance(val, float) and math.isnan(val)):
                out[idx] = seen[val]
    return out


def compute_rank(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        valid: list[tuple[int, float]] = []
        for idx in date_indices:
            val = x[idx]
            if not math.isnan(val):
                valid.append((idx, val))

        n = len(valid)
        if n == 0:
            continue
        elif n == 1:
            out[valid[0][0]] = 0.0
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


def compute_zscore(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        valid_vals: list[float] = []
        for idx in date_indices:
            val = x[idx]
            if not math.isnan(val):
                valid_vals.append(val)

        n = len(valid_vals)
        if n <= 1:
            continue

        mean_val = sum(valid_vals) / n
        var_val = sum((v - mean_val) ** 2 for v in valid_vals) / n
        std_val = math.sqrt(var_val)

        if std_val == 0.0:
            continue

        for idx in date_indices:
            val = x[idx]
            if not math.isnan(val):
                out[idx] = (val - mean_val) / std_val
    return out


def compute_scale(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)
    target_scale = float(case.params.get("scale", 1.0))

    for date_indices in panel.by_date():
        total_abs = 0.0
        for idx in date_indices:
            val = x[idx]
            if not math.isnan(val):
                total_abs += abs(val)

        if total_abs == 0.0:
            for idx in date_indices:
                if not math.isnan(x[idx]):
                    out[idx] = 0.0
            continue

        for idx in date_indices:
            val = x[idx]
            if not math.isnan(val):
                out[idx] = val * (target_scale / total_abs)
    return out


def compute_normalize(panel: Panel, case: OperatorCase) -> np.ndarray:
    use_std = bool(case.params.get("useStd", False))
    limit = float(case.params.get("limit", 0.0))
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        valid_vals: list[float] = []
        for idx in date_indices:
            val = x[idx]
            if not math.isnan(val):
                valid_vals.append(val)

        n = len(valid_vals)
        if n == 0:
            continue

        mean_val = sum(valid_vals) / n

        if use_std:
            if n <= 1:
                continue
            var_val = sum((v - mean_val) ** 2 for v in valid_vals) / (n - 1)
            std_val = math.sqrt(var_val)
            if std_val == 0.0:
                continue

            for idx in date_indices:
                val = x[idx]
                if not math.isnan(val):
                    res = (val - mean_val) / std_val
                    if limit > 0.0:
                        res = max(-limit, min(limit, res))
                    out[idx] = res
        else:
            for idx in date_indices:
                val = x[idx]
                if not math.isnan(val):
                    res = val - mean_val
                    if limit > 0.0:
                        res = max(-limit, min(limit, res))
                    out[idx] = res
    return out


def compute_winsorize(panel: Panel, case: OperatorCase) -> np.ndarray:
    std_param = float(case.params.get("std", 4.0))
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        valid_vals: list[float] = []
        for idx in date_indices:
            val = x[idx]
            if not math.isnan(val):
                valid_vals.append(val)

        n = len(valid_vals)
        if n == 0:
            continue
        elif n == 1:
            out[date_indices[0]] = valid_vals[0]
            continue

        mean_val = sum(valid_vals) / n
        var_val = sum((v - mean_val) ** 2 for v in valid_vals) / n
        std_val = math.sqrt(var_val)

        lower = mean_val - std_param * std_val
        upper = mean_val + std_param * std_val

        for idx in date_indices:
            val = x[idx]
            if not math.isnan(val):
                out[idx] = max(lower, min(upper, val))
    return out


def compute_quantile(panel: Panel, case: OperatorCase) -> np.ndarray:
    driver = str(case.params.get("driver", "gaussian"))
    sigma = float(case.params.get("sigma", 1.0))
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for date_indices in panel.by_date():
        valid: list[tuple[int, float]] = []
        for idx in date_indices:
            val = x[idx]
            if not math.isnan(val):
                valid.append((idx, val))

        n = len(valid)
        if n <= 1:
            continue

        valid.sort(key=lambda item: item[1])
        ranked: dict[int, float] = {}
        i = 0
        while i < n:
            j = i
            while j < n and valid[j][1] == valid[i][1]:
                j += 1
            avg_rank = ((i + 1) + j) / 2.0
            norm_rank = (avg_rank - 1.0) / (n - 1.0)
            for k in range(i, j):
                ranked[valid[k][0]] = norm_rank
            i = j

        for idx, r_val in ranked.items():
            shifted = (1.0 / n) + r_val * (1.0 - 2.0 / n)
            if driver == "gaussian":
                out[idx] = float(scipy.stats.norm.ppf(shifted)) * sigma
            elif driver == "cauchy":
                out[idx] = float(scipy.stats.cauchy.ppf(shifted)) * sigma
            elif driver == "uniform":
                out[idx] = (shifted - 0.5) * sigma
    return out


def compute_bucket(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    skip_both = bool(case.params.get("skipBoth", False))
    skip_begin = bool(case.params.get("skipBegin", False)) or skip_both
    skip_end = bool(case.params.get("skipEnd", False)) or skip_both
    nan_group = bool(case.params.get("NaNGroup", False))

    for date_indices in panel.by_date():
        input_vals: dict[int, float] = {}
        if case.expression.replace(" ", "").startswith("bucket(rank("):
            valid = [(idx, x[idx]) for idx in date_indices if not math.isnan(x[idx])]
            n = len(valid)
            if n > 1:
                valid.sort(key=lambda item: item[1])
                i = 0
                while i < n:
                    j = i
                    while j < n and valid[j][1] == valid[i][1]:
                        j += 1
                    avg_rank = ((i + 1) + j) / 2.0
                    norm_rank = (avg_rank - 1.0) / (n - 1.0)
                    for k in range(i, j):
                        input_vals[valid[k][0]] = norm_rank
                    i = j
            elif n == 1:
                input_vals[valid[0][0]] = 0.0
        else:
            for idx in date_indices:
                input_vals[idx] = x[idx]

        if "range" in case.params:
            range_str = str(case.params["range"])
            parts = [s.strip() for s in range_str.split(",")]
            start, end, step = float(parts[0]), float(parts[1]), float(parts[2])
            num_buckets = int(round((end - start) / step))

            for idx in date_indices:
                val = input_vals.get(idx, float("nan"))
                if math.isnan(val):
                    out[idx] = float(num_buckets + 1) if nan_group else float("nan")
                elif val <= start:
                    out[idx] = float("nan") if skip_begin else -1.0
                elif val > end:
                    out[idx] = float("nan") if skip_end else float(num_buckets)
                else:
                    b_idx = int(math.ceil((val - start) / step)) - 1
                    b_idx = max(0, min(num_buckets - 1, b_idx))
                    out[idx] = float(b_idx)

        elif "buckets" in case.params:
            buckets_str = str(case.params["buckets"])
            boundaries = [float(s.strip()) for s in buckets_str.split(",")]
            m = len(boundaries)

            for idx in date_indices:
                val = input_vals.get(idx, float("nan"))
                if math.isnan(val):
                    out[idx] = float(m + 1) if nan_group else float("nan")
                else:
                    b_idx = 0
                    while b_idx < m and val > boundaries[b_idx]:
                        b_idx += 1
                    if b_idx == 0 and skip_begin:
                        out[idx] = float("nan")
                    elif b_idx == m and skip_end:
                        out[idx] = float("nan")
                    else:
                        out[idx] = float(b_idx)
    return out
