from __future__ import annotations

import math
from typing import Any

import numpy as np

from operator_accuracy.cases import OperatorCase
from operator_accuracy.panel import Panel


def compute_ts_mean(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            valid = [v for v in window if not math.isnan(v)]
            if not valid:
                continue
            out[sym_indices[pos]] = sum(valid) / len(valid)

    return out


def compute_ts_sum(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            valid = [v for v in window if not math.isnan(v)]
            if not valid:
                continue
            out[sym_indices[pos]] = sum(valid)

    return out


def compute_ts_std_dev(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            valid = [v for v in window if not math.isnan(v)]
            n_valid = len(valid)
            if n_valid < 2:
                continue
            mean_val = sum(valid) / n_valid
            var_val = sum((v - mean_val) ** 2 for v in valid) / (n_valid - 1)
            out[sym_indices[pos]] = math.sqrt(var_val)

    return out


def compute_ts_zscore(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1 or d <= 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            if math.isnan(window[-1]):
                continue
            valid = [v for v in window if not math.isnan(v)]
            n_valid = len(valid)
            if n_valid < 2:
                continue
            mean_val = sum(valid) / n_valid
            var_val = sum((v - mean_val) ** 2 for v in valid) / (n_valid - 1)
            if var_val <= 0.0:
                continue
            std_val = math.sqrt(var_val)
            out[sym_indices[pos]] = (window[-1] - mean_val) / std_val

    return out


def compute_ts_delay(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos >= d:
                out[sym_indices[pos]] = x[sym_indices[pos - d]]

    return out


def compute_ts_delta(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos >= d:
                curr_val = x[sym_indices[pos]]
                prev_val = x[sym_indices[pos - d]]
                if not math.isnan(curr_val) and not math.isnan(prev_val):
                    out[sym_indices[pos]] = curr_val - prev_val

    return out


def compute_ts_product(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            valid = [v for v in window if not math.isnan(v)]
            if not valid:
                continue
            prod_val = 1.0
            for v in valid:
                prod_val *= v
            out[sym_indices[pos]] = prod_val

    return out


def compute_ts_rank(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    constant = float(case.params.get("constant", 0.0))
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            if math.isnan(window[-1]):
                continue
            valid = [v for v in window if not math.isnan(v)]
            n_valid = len(valid)
            if n_valid <= 1:
                out[sym_indices[pos]] = 0.0 + constant
                continue

            last_val = window[-1]
            less_count = sum(1 for v in valid if v < last_val)
            equal_count = sum(1 for v in valid if v == last_val)
            avg_0based_rank = less_count + (equal_count - 1) / 2.0
            out[sym_indices[pos]] = (avg_0based_rank / (n_valid - 1)) + constant

    return out


def compute_ts_arg_max(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            valid_idx = [(j, v) for j, v in enumerate(window) if not math.isnan(v)]
            if not valid_idx:
                continue

            max_val = max(v for _, v in valid_idx)
            first_idx = next(j for j, v in valid_idx if v == max_val)
            out[sym_indices[pos]] = float(d - 1 - first_idx)

    return out


def compute_ts_arg_min(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            valid_idx = [(j, v) for j, v in enumerate(window) if not math.isnan(v)]
            if not valid_idx:
                continue

            min_val = min(v for _, v in valid_idx)
            first_idx = next(j for j, v in valid_idx if v == min_val)
            out[sym_indices[pos]] = float(d - 1 - first_idx)

    return out


def compute_ts_count_nans(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            start_pos = max(0, pos - d + 1)
            window = [x[sym_indices[j]] for j in range(start_pos, pos + 1)]
            out[sym_indices[pos]] = float(sum(1 for v in window if math.isnan(v)))

    return out


def compute_ts_av_diff(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            curr_val = x[sym_indices[pos]]
            if math.isnan(curr_val):
                continue
            start_pos = max(0, pos - d + 1)
            window = [x[sym_indices[j]] for j in range(start_pos, pos + 1)]
            valid_vals = [v for v in window if not math.isnan(v)]
            if not valid_vals:
                continue
            mean_val = sum(valid_vals) / len(valid_vals)
            out[sym_indices[pos]] = curr_val - mean_val

    return out


def compute_ts_scale(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    constant = float(case.params.get("constant", 0.0))
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            if math.isnan(window[-1]):
                continue
            valid = [v for v in window if not math.isnan(v)]
            if not valid:
                continue
            min_val = min(valid)
            max_val = max(valid)
            if max_val == min_val:
                continue
            out[sym_indices[pos]] = ((window[-1] - min_val) / (max_val - min_val)) + constant

    return out


def compute_last_diff_value(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            curr_val = x[sym_indices[pos]]
            if math.isnan(curr_val):
                continue
            start_pos = max(0, pos - d)
            found = False
            for j in range(pos - 1, start_pos - 1, -1):
                prev_val = x[sym_indices[j]]
                if not math.isnan(prev_val) and prev_val != curr_val:
                    out[sym_indices[pos]] = prev_val
                    found = True
                    break
            if not found:
                out[sym_indices[pos]] = np.nan

    return out


def compute_ts_decay_linear(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    dense = bool(case.params.get("dense", True))
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)
    sum_weights = d * (d + 1) / 2.0

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]

            if dense:
                if any(math.isnan(v) for v in window):
                    continue
                w_sum = sum((j + 1) * window[j] for j in range(d))
                out[sym_indices[pos]] = w_sum / sum_weights
            else:
                w_sum = sum((j + 1) * (0.0 if math.isnan(window[j]) else window[j]) for j in range(d))
                out[sym_indices[pos]] = w_sum / sum_weights

    return out


def compute_ts_corr(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    y = panel.col("y")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            wx = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            wy = [y[sym_indices[pos - d + 1 + j]] for j in range(d)]
            pairs = [(vx, vy) for vx, vy in zip(wx, wy) if not math.isnan(vx) and not math.isnan(vy)]
            n = len(pairs)
            if n < 2:
                continue

            vxs = [p[0] for p in pairs]
            vys = [p[1] for p in pairs]
            mean_x = sum(vxs) / n
            mean_y = sum(vys) / n
            cov_val = sum((vxs[j] - mean_x) * (vys[j] - mean_y) for j in range(n))
            var_x = sum((v - mean_x) ** 2 for v in vxs)
            var_y = sum((v - mean_y) ** 2 for v in vys)

            denom = math.sqrt(var_x * var_y)
            if denom == 0.0:
                continue
            out[sym_indices[pos]] = cov_val / denom

    return out


def compute_ts_covariance(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    y = panel.col("y")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1:
                continue
            wx = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            wy = [y[sym_indices[pos - d + 1 + j]] for j in range(d)]
            pairs = [(vx, vy) for vx, vy in zip(wx, wy) if not math.isnan(vx) and not math.isnan(vy)]
            n = len(pairs)
            if n < 2:
                continue

            vxs = [p[0] for p in pairs]
            vys = [p[1] for p in pairs]
            mean_x = sum(vxs) / n
            mean_y = sum(vys) / n
            cov_val = sum((vxs[j] - mean_x) * (vys[j] - mean_y) for j in range(n))
            out[sym_indices[pos]] = cov_val / (n - 1)

    return out


def compute_ts_regression(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    rettype = int(case.params.get("rettype", 0))
    lag = int(case.params.get("lag", 0))

    expr = case.expression
    prefix = "ts_regression("
    call_str = expr[expr.find(prefix) + len(prefix) : expr.rfind(")")]
    args = [a.strip() for a in call_str.split(",")]
    arg_y = args[0]
    arg_x = args[1]

    col_y = panel.col(arg_y) if arg_y in panel.frame.columns else panel.col("y")
    col_x = panel.col(arg_x) if arg_x in panel.frame.columns else panel.col("x")

    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            start_pos = max(0, pos - d + 1)
            valid_pairs: list[tuple[float, float]] = []

            for j in range(start_pos, pos + 1):
                lag_pos = j - lag
                if lag_pos < 0:
                    continue
                vy = col_y[sym_indices[j]]
                vx = col_x[sym_indices[lag_pos]]
                if not math.isnan(vy) and not math.isnan(vx):
                    valid_pairs.append((vx, vy))

            n = len(valid_pairs)
            if n < 2 or (rettype in (7, 8, 9) and n < 3):
                continue

            sum_x = sum(p[0] for p in valid_pairs)
            sum_y = sum(p[1] for p in valid_pairs)
            mean_x = sum_x / n
            mean_y = sum_y / n

            ss_xx = sum((p[0] - mean_x) ** 2 for p in valid_pairs)
            ss_yy = sum((p[1] - mean_y) ** 2 for p in valid_pairs)
            ss_xy = sum((p[0] - mean_x) * (p[1] - mean_y) for p in valid_pairs)

            if ss_xx <= 0.0:
                continue

            beta = ss_xy / ss_xx
            alpha = mean_y - beta * mean_x

            today_lag_pos = pos - lag
            today_x = col_x[sym_indices[today_lag_pos]] if today_lag_pos >= 0 else np.nan
            today_y = col_y[sym_indices[pos]]

            if rettype == 0:
                if math.isnan(today_x) or math.isnan(today_y):
                    continue
                y_hat_today = alpha + beta * today_x
                out[sym_indices[pos]] = today_y - y_hat_today
            elif rettype == 1:
                out[sym_indices[pos]] = alpha
            elif rettype == 2:
                out[sym_indices[pos]] = beta
            elif rettype == 3:
                if math.isnan(today_x):
                    continue
                out[sym_indices[pos]] = alpha + beta * today_x
            elif rettype == 4:
                sse = sum((p[1] - (alpha + beta * p[0])) ** 2 for p in valid_pairs)
                out[sym_indices[pos]] = sse
            elif rettype == 5:
                out[sym_indices[pos]] = ss_yy
            elif rettype == 6:
                if ss_yy <= 0.0:
                    continue
                else:
                    sse = sum((p[1] - (alpha + beta * p[0])) ** 2 for p in valid_pairs)
                    out[sym_indices[pos]] = max(0.0, 1.0 - (sse / ss_yy))
            elif rettype == 7:
                sse = sum((p[1] - (alpha + beta * p[0])) ** 2 for p in valid_pairs)
                out[sym_indices[pos]] = sse / (n - 2)
            elif rettype == 8:
                sse = sum((p[1] - (alpha + beta * p[0])) ** 2 for p in valid_pairs)
                mse = sse / (n - 2)
                out[sym_indices[pos]] = math.sqrt(mse / ss_xx)
            elif rettype == 9:
                sse = sum((p[1] - (alpha + beta * p[0])) ** 2 for p in valid_pairs)
                mse = sse / (n - 2)
                out[sym_indices[pos]] = math.sqrt(mse * (1.0 / n + (mean_x ** 2) / ss_xx))

    return out


def compute_ts_quantile(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            if pos < d - 1 or d <= 1:
                continue
            window = [x[sym_indices[pos - d + 1 + j]] for j in range(d)]
            if math.isnan(window[-1]):
                continue
            valid = [v for v in window if not math.isnan(v)]
            n_valid = len(valid)
            if n_valid < 2:
                continue
            mean_val = sum(valid) / n_valid
            var_val = sum((v - mean_val) ** 2 for v in valid) / (n_valid - 1)
            if var_val <= 0.0:
                out[sym_indices[pos]] = 0.0
                continue
            std_val = math.sqrt(var_val)
            out[sym_indices[pos]] = (window[-1] - mean_val) / std_val

    return out


def compute_ts_backfill(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    k = int(case.params.get("k", 1))
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            curr_val = x[sym_indices[pos]]
            if not math.isnan(curr_val):
                out[sym_indices[pos]] = curr_val
                continue

            start_pos = max(0, pos - d + 1) if k <= 1 else 0
            found_vals: list[float] = []
            for j in range(pos, start_pos - 1, -1):
                val = x[sym_indices[j]]
                if not math.isnan(val):
                    found_vals.append(val)
                    if len(found_vals) == k:
                        break

            if len(found_vals) == k:
                out[sym_indices[pos]] = found_vals[-1]
            else:
                out[sym_indices[pos]] = np.nan

    return out


def compute_kth_element(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params["d"])
    k = int(case.params.get("k", 1))
    ignore_str = str(case.params.get("ignore", "NaN"))

    tokens = ignore_str.split()
    ignore_nan = any(t.lower() == "nan" for t in tokens)
    ignore_nums: set[float] = set()
    for t in tokens:
        try:
            ignore_nums.add(float(t))
        except ValueError:
            pass

    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            start_pos = max(0, pos - d + 1)
            found_count = 0
            res = np.nan

            for j in range(pos, start_pos - 1, -1):
                val = x[sym_indices[j]]
                if math.isnan(val):
                    if ignore_nan:
                        continue
                else:
                    if val in ignore_nums:
                        continue

                found_count += 1
                if found_count == k:
                    res = val
                    break

            out[sym_indices[pos]] = res

    return out


def compute_days_from_last_change(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        run_start = 0
        last_val: float | None = None
        last_is_nan = False

        for pos in range(m):
            val = x[sym_indices[pos]]
            is_nan_val = math.isnan(val)
            changed = (
                pos == 0
                or is_nan_val != last_is_nan
                or (not is_nan_val and not last_is_nan and val != last_val)
            )
            if changed:
                run_start = pos

            out[sym_indices[pos]] = float(pos - run_start)
            last_val = val
            last_is_nan = is_nan_val

    return out


def compute_ts_step(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = float(case.params.get("d", 1))
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    for sym_indices in panel.by_symbol():
        m = len(sym_indices)
        for pos in range(m):
            out[sym_indices[pos]] = float((pos + 1) * d)

    return out
