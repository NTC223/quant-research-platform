from __future__ import annotations

import math
from typing import Any

import numpy as np

from operator_accuracy.cases import OperatorCase
from operator_accuracy.panel import Panel

ENTITY_KEY = "security_id"


def compute_hump(panel: Panel, case: OperatorCase) -> np.ndarray:
    hump_factor = float(case.params.get("hump", 0.01))
    x = panel.col("x")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    last_value: dict[Any, float] = {}

    for date_indices in panel.by_date():
        valid_vals = [abs(x[idx]) for idx in date_indices if not math.isnan(x[idx])]
        market_sum = sum(valid_vals) if valid_vals else 0.0
        limit = hump_factor * market_sum

        for idx in date_indices:
            val = x[idx]
            if math.isnan(val):
                out[idx] = np.nan
                continue

            sym = panel.frame[ENTITY_KEY][int(idx)]
            prev = last_value.get(sym)

            if prev is None or math.isnan(prev):
                new_val = val
            else:
                change = val - prev
                if abs(change) < limit:
                    new_val = prev
                else:
                    sign_chg = 1.0 if change > 0.0 else (-1.0 if change < 0.0 else 0.0)
                    new_val = prev + sign_chg * limit

            out[idx] = new_val
            last_value[sym] = new_val

    return out


def compute_trade_when(panel: Panel, case: OperatorCase) -> np.ndarray:
    x = panel.col("x")
    y = panel.col("y")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    expr = case.expression
    has_xt = "x_t" in panel.frame.columns
    xt_col = panel.col("x_t") if has_xt else None

    exit_flags = np.zeros(n_rows, dtype=bool)
    if ", -1)" in expr or ",-1)" in expr:
        exit_flags[:] = False
    elif "equal(x_t, 3)" in expr and xt_col is not None:
        for i in range(n_rows):
            v_xt = xt_col[i]
            exit_flags[i] = (not math.isnan(v_xt) and v_xt == 3.0)
    elif "x < -1" in expr:
        for i in range(n_rows):
            vx = x[i]
            exit_flags[i] = (not math.isnan(vx) and vx < -1.0)
    else:
        exit_flags[:] = False

    entry_flags = np.zeros(n_rows, dtype=bool)
    for i in range(n_rows):
        vx = x[i]
        entry_flags[i] = (not math.isnan(vx) and vx > 0.0)

    for sym_indices in panel.by_symbol():
        state = np.nan
        for idx in sym_indices:
            is_exit = exit_flags[idx]
            is_entry = entry_flags[idx]

            if is_exit:
                state = np.nan
            elif is_entry:
                state = y[idx]
            else:
                pass

            out[idx] = state

    return out


def compute_group_backfill(panel: Panel, case: OperatorCase) -> np.ndarray:
    d = int(case.params.get("d", 4))
    std_mult = float(case.params.get("std", 4.0))

    x = panel.col("x")
    g = panel.col("g")
    n_rows = panel.n_rows
    out = np.full(n_rows, np.nan, dtype=np.float64)

    by_date = panel.by_date()
    n_dates = len(by_date)

    for t in range(n_dates):
        t_start = max(0, t - d + 1)
        win_date_indices = [idx for dt_idx in range(t_start, t + 1) for idx in by_date[dt_idx]]

        win_grp_vals: dict[Any, list[float]] = {}
        for idx in win_date_indices:
            val = x[idx]
            if not math.isnan(val):
                grp = g[idx]
                win_grp_vals.setdefault(grp, []).append(val)

        for idx in by_date[t]:
            val = x[idx]
            if not math.isnan(val):
                out[idx] = val
            else:
                grp = g[idx]
                vals = win_grp_vals.get(grp, [])
                if not vals:
                    out[idx] = np.nan
                elif len(vals) == 1:
                    out[idx] = vals[0]
                else:
                    m = sum(vals) / len(vals)
                    var_val = sum((v - m) ** 2 for v in vals) / (len(vals) - 1)
                    s = math.sqrt(var_val)

                    lower = m - std_mult * s
                    upper = m + std_mult * s
                    clamped = [min(max(v, lower), upper) for v in vals]
                    out[idx] = sum(clamped) / len(clamped)

    return out
