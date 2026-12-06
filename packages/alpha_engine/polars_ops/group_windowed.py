from __future__ import annotations

from typing import Callable
import numpy as np
import polars as pl

from .config_guard import config_number


def _winsorized_mean(pool: np.ndarray, std: float) -> float:
    pool = pool[~np.isnan(pool)]
    if pool.size == 0:
        return np.nan
    mean = pool.mean()
    if pool.size < 2:
        return float(mean)
    sd = pool.std(ddof=1)
    if not np.isfinite(sd) or sd == 0:
        return float(mean)
    return float(np.clip(pool, mean - std * sd, mean + std * sd).mean())


def _group_backfill(x: pl.Expr, g: pl.Expr, d, std: float = 4.0) -> pl.Expr:
    std = config_number(std, "group_backfill", "std")
    window = int(d)

    def _batch(s: pl.Series) -> pl.Series:
        frame = s.struct.unnest()
        dates = frame["__date"].to_numpy()
        groups = frame["__g"].to_list()
        values = frame["__x"].to_numpy(allow_copy=True).astype("float64")
        out = values.copy()

        order = np.argsort(dates, kind="stable")
        unique_dates = list(dict.fromkeys(dates[order].tolist()))
        rows_by_date = {u: np.flatnonzero(dates == u) for u in unique_dates}

        for i, today in enumerate(unique_dates):
            window_dates = unique_dates[max(0, i - window + 1): i + 1]
            window_rows = np.concatenate([rows_by_date[u] for u in window_dates])
            today_rows = rows_by_date[today]
            for group_value in {groups[r] for r in today_rows if groups[r] is not None}:
                pool_rows = [r for r in window_rows if groups[r] == group_value]
                filler = _winsorized_mean(values[pool_rows], std)
                if np.isnan(filler):
                    continue
                for r in today_rows:
                    if groups[r] == group_value and np.isnan(values[r]):
                        out[r] = filler
        return pl.Series(out, nan_to_null=True)

    return pl.struct(
        pl.col("date").alias("__date"), x.alias("__x"), g.alias("__g")
    ).map_batches(_batch, return_dtype=pl.Float64)


GROUP_WINDOWED_OPERATORS: dict[str, Callable[..., pl.Expr]] = {
    "group_backfill": _group_backfill,
}
