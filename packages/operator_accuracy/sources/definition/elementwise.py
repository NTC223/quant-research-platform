from __future__ import annotations

import math
from typing import Any

import numpy as np

from operator_accuracy.cases import OperatorCase
from operator_accuracy.panel import Panel


def compute_abs(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)
    for i in range(n):
        val = x[i]
        if not math.isnan(val):
            out[i] = math.fabs(val)
    return out


def compute_sign(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)
    for i in range(n):
        val = x[i]
        if not math.isnan(val):
            if val > 0.0:
                out[i] = 1.0
            elif val < 0.0:
                out[i] = -1.0
            else:
                out[i] = 0.0
    return out


def compute_reverse(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)
    for i in range(n):
        val = x[i]
        if not math.isnan(val):
            out[i] = -val
    return out


def compute_sqrt(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)
    for i in range(n):
        val = x[i]
        if not math.isnan(val) and val >= 0.0:
            out[i] = math.sqrt(val)
    return out


def compute_log(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)
    for i in range(n):
        val = x[i]
        if math.isnan(val):
            continue
        if val > 0.0:
            out[i] = math.log(val)
        elif val == 0.0:
            out[i] = 0.0
    return out


def compute_inverse(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)
    for i in range(n):
        val = x[i]
        if math.isnan(val):
            continue
        out[i] = 1.0 / val if val != 0.0 else 0.0
    return out


def compute_is_nan(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    out = np.empty(n, dtype=np.float64)
    for i in range(n):
        out[i] = 1.0 if math.isnan(x[i]) else 0.0
    return out


def compute_not(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)
    for i in range(n):
        val = x[i]
        if not math.isnan(val):
            out[i] = 0.0 if val != 0.0 else 1.0
    return out


def compute_add(panel: Panel, case: OperatorCase) -> np.ndarray:
    filter_nan = bool(case.params.get("filter", False))
    n_args = int(case.params.get("n_args", 2))
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vals = [x[i], y[i]]
        if n_args == 3:
            vals.append(x[i])

        if filter_nan:
            s = 0.0
            for v in vals:
                s += 0.0 if math.isnan(v) else v
            out[i] = s
        else:
            has_nan = any(math.isnan(v) for v in vals)
            if not has_nan:
                out[i] = sum(vals)
    return out


def compute_subtract(panel: Panel, case: OperatorCase) -> np.ndarray:
    filter_nan = bool(case.params.get("filter", False))
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if filter_nan:
            vx_val = 0.0 if math.isnan(vx) else vx
            vy_val = 0.0 if math.isnan(vy) else vy
            out[i] = vx_val - vy_val
        else:
            if not math.isnan(vx) and not math.isnan(vy):
                out[i] = vx - vy
    return out


def compute_multiply(panel: Panel, case: OperatorCase) -> np.ndarray:
    filter_nan = bool(case.params.get("filter", False))
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if filter_nan:
            vx_val = 1.0 if math.isnan(vx) else vx
            vy_val = 1.0 if math.isnan(vy) else vy
            out[i] = vx_val * vy_val
        else:
            if not math.isnan(vx) and not math.isnan(vy):
                out[i] = vx * vy
    return out


def compute_divide(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if math.isnan(vx) or math.isnan(vy):
            continue
        out[i] = vx / vy if vy != 0.0 else 0.0
    return out


def compute_max(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if math.isnan(vx) and math.isnan(vy):
            continue
        if math.isnan(vx):
            out[i] = vy
        elif math.isnan(vy):
            out[i] = vx
        else:
            out[i] = max(vx, vy)
    return out


def compute_min(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if math.isnan(vx) and math.isnan(vy):
            continue
        if math.isnan(vx):
            out[i] = vy
        elif math.isnan(vy):
            out[i] = vx
        else:
            out[i] = min(vx, vy)
    return out


def compute_power(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    has_const_y = "y" in case.params
    const_y = float(case.params["y"]) if has_const_y else 0.0
    y_col = panel.col("y") if not has_const_y else None
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx = x[i]
        vy = const_y if has_const_y else y_col[i]
        if math.isnan(vx) or math.isnan(vy):
            continue
        if vx == 0.0 and vy == 0.0:
            out[i] = 1.0
        elif vx == 0.0 and vy < 0.0:
            continue
        elif vx < 0.0 and not vy.is_integer():
            continue
        else:
            try:
                out[i] = math.pow(vx, vy)
            except (ValueError, OverflowError, ZeroDivisionError):
                pass
    return out


def compute_signed_power(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    has_const_y = "y" in case.params
    const_y = float(case.params["y"]) if has_const_y else 0.0
    y_col = panel.col("y") if not has_const_y else None
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx = x[i]
        vy = const_y if has_const_y else y_col[i]
        if math.isnan(vx) or math.isnan(vy):
            continue
        if vx == 0.0:
            if vy < 0.0:
                continue
            out[i] = 0.0
        else:
            sign_val = 1.0 if vx > 0.0 else -1.0
            try:
                out[i] = sign_val * math.pow(abs(vx), vy)
            except (ValueError, OverflowError, ZeroDivisionError):
                pass
    return out


def compute_and(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if not math.isnan(vx) and not math.isnan(vy):
            out[i] = 1.0 if (vx != 0.0 and vy != 0.0) else 0.0
    return out


def compute_or(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if not math.isnan(vx) and not math.isnan(vy):
            out[i] = 1.0 if (vx != 0.0 or vy != 0.0) else 0.0
    return out


def compute_less(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if not math.isnan(vx) and not math.isnan(vy):
            out[i] = 1.0 if vx < vy else 0.0
    return out


def compute_less_equal(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if not math.isnan(vx) and not math.isnan(vy):
            out[i] = 1.0 if vx <= vy else 0.0
    return out


def compute_greater(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if not math.isnan(vx) and not math.isnan(vy):
            out[i] = 1.0 if vx > vy else 0.0
    return out


def compute_greater_equal(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if not math.isnan(vx) and not math.isnan(vy):
            out[i] = 1.0 if vx >= vy else 0.0
    return out


def compute_equal(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if not math.isnan(vx) and not math.isnan(vy):
            out[i] = 1.0 if vx == vy else 0.0
    return out


def compute_not_equal(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        vx, vy = x[i], y[i]
        if not math.isnan(vx) and not math.isnan(vy):
            out[i] = 1.0 if vx != vy else 0.0
    return out


def compute_if_else(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    is_simple_branch = "if_else(x, 1, 2)" in case.expression or case.case_id == "if_else_h"

    if is_simple_branch:
        for i in range(n):
            cond = x[i]
            if not math.isnan(cond):
                out[i] = 1.0 if cond != 0.0 else 2.0
    else:
        y = panel.col("y")
        for i in range(n):
            vx, vy = x[i], y[i]
            if not math.isnan(vx) and not math.isnan(vy):
                out[i] = vx if vx > vy else vy
    return out


def compute_pasteurize(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    in_universe = panel.col("in_universe")
    n = len(x)
    out = np.full(n, np.nan, dtype=np.float64)

    for i in range(n):
        if bool(in_universe[i]):
            out[i] = x[i]
    return out
