from __future__ import annotations

import datetime as dt
from typing import Sequence

import numpy as np
import polars as pl

from alpha_engine.entity import ENTITY_KEY
from operator_accuracy.panel import Panel, make_panel

SCENARIOS: tuple[str, ...] = (
    "rw_clean",
    "nan_sparse",
    "nan_block",
    "constant",
    "ties",
    "extreme",
    "short",
    "groups",
)

SEED: int = 20260925
BASE_DATE: dt.date = dt.date(2020, 1, 1)


def build_scenario(name: str, n_symbols: int = 50, n_days: int = 500) -> Panel:
    if name not in SCENARIOS:
        raise ValueError(f"Unknown scenario '{name}'. Must be one of {SCENARIOS}")

    rng = np.random.default_rng(SEED + SCENARIOS.index(name))

    if name == "short":
        n_days = 40
    if name == "groups":
        n_symbols = 50

    dates = [BASE_DATE + dt.timedelta(days=i) for i in range(n_days)]
    symbols = [f"S{i:03d}" for i in range(n_symbols)]

    if name == "groups":
        group_map: dict[str, str] = {}
        idx = 0
        sizes = [1, 2, 7, 15, 25]
        for g_idx, sz in enumerate(sizes):
            for _ in range(sz):
                group_map[symbols[idx]] = f"G{g_idx}"
                idx += 1
    else:
        group_map = {sym: f"G{i % 5}" for i, sym in enumerate(symbols)}

    all_symbols: list[str] = []
    all_dates: list[dt.date] = []
    all_groups: list[str] = []
    all_x: list[float] = []
    all_y: list[float] = []

    for sym in symbols:
        ret_x = rng.normal(0.0, 0.01, size=n_days)
        ret_y = rng.normal(0.0, 0.01, size=n_days)
        x_sym = 100.0 * np.exp(np.cumsum(ret_x))
        y_sym = 100.0 * np.exp(np.cumsum(ret_y))

        if name == "nan_block":
            if n_days >= 3:
                x_sym[0:3] = np.nan
            if n_days >= 75:
                x_sym[10:75] = np.nan
        elif name == "constant":
            if n_days >= 170:
                x_sym[100:170] = float(np.round(x_sym[100]))
            if n_days >= 370:
                y_sym[300:370] = float(np.round(y_sym[300]))
        elif name == "ties":
            x_sym = np.round(x_sym / 5.0) * 5.0
            y_sym = np.round(y_sym)

        all_symbols.extend([sym] * n_days)
        all_dates.extend(dates)
        all_groups.extend([group_map[sym]] * n_days)
        all_x.extend(x_sym.tolist())
        all_y.extend(y_sym.tolist())

    x_arr = np.array(all_x, dtype=np.float64)
    y_arr = np.array(all_y, dtype=np.float64)
    total_rows = len(x_arr)

    if name == "nan_sparse":
        mask_x = rng.random(size=total_rows) < 0.05
        mask_y = rng.random(size=total_rows) < 0.05
        x_arr[mask_x] = np.nan
        y_arr[mask_y] = np.nan
    elif name == "extreme":
        sign = rng.choice([-1.0, 1.0], size=total_rows)
        exponent = rng.uniform(-12.0, 12.0, size=total_rows)
        x_arr = sign * (10.0 ** exponent)

    in_univ = rng.random(size=total_rows) >= 0.10

    df = pl.DataFrame({
        "date": all_dates,
        ENTITY_KEY: all_symbols,
        "x": x_arr,
        "y": y_arr,
        "g": all_groups,
        "in_universe": in_univ,
    })

    return make_panel(df)
