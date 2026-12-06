from __future__ import annotations

from typing import Callable
import numpy as np
import polars as pl

from ..entity import ENTITY_KEY
from .config_guard import config_number


def _hump(x: pl.Expr, hump: float = 0.01) -> pl.Expr:
    threshold = config_number(hump, "hump", "hump")

    def _batch(s: pl.Series) -> pl.Series:
        frame = s.struct.unnest()
        dates = frame["__date"].to_numpy()
        symbols = frame["__symbol"].to_list()
        values = frame["__x"].to_numpy(allow_copy=True).astype("float64")

        unique_dates = list(dict.fromkeys(dates.tolist()))
        unique_symbols = list(dict.fromkeys(symbols))
        col_of = {sym: j for j, sym in enumerate(unique_symbols)}
        row_of = {day: i for i, day in enumerate(unique_dates)}

        grid = np.full((len(unique_dates), len(unique_symbols)), np.nan)
        origin = np.full((len(unique_dates), len(unique_symbols)), -1, dtype="int64")
        for pos, (day, sym) in enumerate(zip(dates.tolist(), symbols)):
            grid[row_of[day], col_of[sym]] = values[pos]
            origin[row_of[day], col_of[sym]] = pos

        limit = np.nansum(np.abs(grid), axis=1) * threshold
        result = np.full_like(grid, np.nan)
        state = grid[0].copy()
        result[0] = state
        for i in range(1, len(unique_dates)):
            current = grid[i]
            change = current - state
            triggered = np.abs(change) >= limit[i]
            clamped = state + np.sign(change) * limit[i]
            row = np.where(triggered, clamped, state)
            row = np.where(np.isnan(state), current, row)
            row = np.where(np.isnan(current), np.nan, row)
            result[i] = row
            state = np.where(np.isnan(current), state, row)

        out = np.full(len(values), np.nan)
        mask = origin >= 0
        out[origin[mask]] = result[mask]
        return pl.Series(out, nan_to_null=True)

    return pl.struct(
        pl.col("date").alias("__date"),
        pl.col(ENTITY_KEY).alias("__symbol"),
        x.alias("__x"),
    ).map_batches(_batch, return_dtype=pl.Float64)


SEQUENTIAL_OPERATORS: dict[str, Callable[..., pl.Expr]] = {"hump": _hump}
