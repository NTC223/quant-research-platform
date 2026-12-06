from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Callable
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
import polars as pl

from ..entity import ENTITY_KEY
from ..errors import EvaluationError
from .config_guard import config_int, config_number

WINDOW_CHUNK_ELEMENTS: int = 8_000_000


def window_threads() -> int:
    val = os.getenv("ALPHA_ENGINE_WINDOW_THREADS")
    if val is not None:
        try:
            return max(1, int(val))
        except (ValueError, TypeError):
            pass
    return 4


def segment_starts(ids: np.ndarray) -> np.ndarray:
    n = len(ids)
    if n == 0:
        return np.empty(0, dtype=np.int64)
    is_new = np.empty(n, dtype=bool)
    is_new[0] = True
    is_new[1:] = ids[1:] != ids[:-1]
    starts = np.flatnonzero(is_new)
    if len(np.unique(ids[starts])) != len(starts):
        raise EvaluationError(
            "Cột ENTITY_KEY không liền khối: cùng một mã xuất hiện ở nhiều đoạn rời rạc trong cột"
        )
    lengths = np.diff(np.append(starts, n))
    return np.repeat(starts, lengths)


def segmented_windows(
    values: np.ndarray,
    group_start: np.ndarray,
    d: int,
    lo: int,
    hi: int,
) -> np.ndarray:
    if hi <= lo:
        return np.empty((0, d), dtype=np.float64)

    start_idx = lo - d + 1
    if start_idx < 0:
        pad_len = -start_idx
        chunk_padded = np.concatenate([
            np.full(pad_len, np.nan, dtype=np.float64),
            values[0:hi],
        ])
    else:
        chunk_padded = values[start_idx:hi]

    win = sliding_window_view(chunk_padded, d).copy()

    t = np.arange(lo, hi)
    pos = t - group_start[lo:hi]
    j = np.arange(d)
    cutoff = (d - 1 - pos)[:, None]
    win[j < cutoff] = np.nan

    return win


def rows_windows(
    values: np.ndarray,
    group_start: np.ndarray,
    d: int,
    rows: np.ndarray,
) -> np.ndarray:
    k = len(rows)
    if k == 0:
        return np.empty((0, d), dtype=np.float64)

    rows = np.asarray(rows, dtype=np.int64)
    j = np.arange(d)
    idx = rows[:, None] - d + 1 + j[None, :]
    pos = rows - group_start[rows]
    cutoff = (d - 1 - pos)[:, None]

    idx_safe = np.maximum(idx, 0)
    win = values[idx_safe].astype(np.float64, copy=False) if values.dtype != np.float64 else values[idx_safe].copy()
    win[j[None, :] < cutoff] = np.nan
    return win


def rolling_apply(
    expr: pl.Expr,
    d: int,
    fn: Callable[[np.ndarray], np.ndarray],
    min_samples: int | None = None,
    require_full_length: bool = False,
) -> pl.Expr:
    d = int(d)
    if d <= 0:
        raise ValueError("Window arguments must be positive")
    need = d if min_samples is None else int(min_samples)

    def _batch(series: pl.Series) -> pl.Series:
        n = len(series)
        if n == 0:
            return pl.Series(dtype=pl.Float64)
        values = series.struct.field("v").to_numpy(allow_copy=True)
        if values.dtype != np.float64:
            values = values.astype(np.float64, copy=False)
        ids = series.struct.field("k").to_numpy(allow_copy=True)
        try:
            group_start = segment_starts(ids)
            order = None
        except EvaluationError:
            order = np.argsort(ids, kind="stable")
            ids = ids[order]
            values = values[order]
            group_start = segment_starts(ids)

        ok = ~np.isnan(values)
        c = np.concatenate(([0], np.cumsum(ok)))
        count = c[np.arange(n) + 1] - c[np.maximum(np.arange(n) - d + 1, group_start)]

        pos = np.arange(n) - group_start
        valid_row = count >= need
        if require_full_length:
            valid_row &= pos >= d - 1

        target_rows = np.flatnonzero(valid_row)
        out = np.full(n, np.nan, dtype=np.float64)

        if len(target_rows) > 0:
            chunk_rows = max(1, WINDOW_CHUNK_ELEMENTS // d)
            num_targets = len(target_rows)
            chunks = [target_rows[i : i + chunk_rows] for i in range(0, num_targets, chunk_rows)]
            threads = window_threads()

            if len(chunks) == 1 or threads == 1:
                for chunk_r in chunks:
                    win = rows_windows(values, group_start, d, chunk_r)
                    out[chunk_r] = np.asarray(fn(win), dtype=np.float64)
            else:
                def _worker(chunk_r: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
                    win = rows_windows(values, group_start, d, chunk_r)
                    res = np.asarray(fn(win), dtype=np.float64)
                    return chunk_r, res

                with ThreadPoolExecutor(max_workers=threads) as executor:
                    futures = [executor.submit(_worker, chunk_r) for chunk_r in chunks]
                    for fut in futures:
                        chunk_r, res = fut.result()
                        out[chunk_r] = res

        if order is not None:
            res = out
            out = np.empty(n, dtype=np.float64)
            out[order] = res

        return pl.Series(out, nan_to_null=True)

    return pl.struct([expr.alias("v"), pl.col(ENTITY_KEY).alias("k")]).map_batches(
        _batch, return_dtype=pl.Float64
    )


def rolling_apply2(
    y: pl.Expr,
    x: pl.Expr,
    d: int,
    fn: Callable[[np.ndarray, np.ndarray], np.ndarray],
    min_samples: int | None = None,
    skip_below: int = 0,
) -> pl.Expr:
    d = int(d)
    if d <= 0:
        raise ValueError("Window arguments must be positive")
    need = d if min_samples is None else int(min_samples)

    def _batch(series: pl.Series) -> pl.Series:
        n = len(series)
        if n == 0:
            return pl.Series(dtype=pl.Float64)
        y_vals = series.struct.field("y").to_numpy(allow_copy=True)
        if y_vals.dtype != np.float64:
            y_vals = y_vals.astype(np.float64, copy=False)
        x_vals = series.struct.field("x").to_numpy(allow_copy=True)
        if x_vals.dtype != np.float64:
            x_vals = x_vals.astype(np.float64, copy=False)
        ids = series.struct.field("k").to_numpy(allow_copy=True)
        try:
            group_start = segment_starts(ids)
            order = None
        except EvaluationError:
            order = np.argsort(ids, kind="stable")
            ids = ids[order]
            y_vals = y_vals[order]
            x_vals = x_vals[order]
            group_start = segment_starts(ids)

        ok = (~np.isnan(y_vals)) & (~np.isnan(x_vals))
        c = np.concatenate(([0], np.cumsum(ok)))
        count = c[np.arange(n) + 1] - c[np.maximum(np.arange(n) - d + 1, group_start)]

        threshold = max(need if need > 1 else 0, int(skip_below))
        valid_row = count >= threshold

        target_rows = np.flatnonzero(valid_row)
        out = np.full(n, np.nan, dtype=np.float64)

        if len(target_rows) > 0:
            chunk_rows = max(1, WINDOW_CHUNK_ELEMENTS // d)
            num_targets = len(target_rows)
            chunks = [target_rows[i : i + chunk_rows] for i in range(0, num_targets, chunk_rows)]
            threads = window_threads()

            if len(chunks) == 1 or threads == 1:
                for chunk_r in chunks:
                    wy = rows_windows(y_vals, group_start, d, chunk_r)
                    wx = rows_windows(x_vals, group_start, d, chunk_r)
                    res = np.asarray(fn(wy, wx), dtype=np.float64)
                    if need > 1:
                        valid = ((~np.isnan(wy)) & (~np.isnan(wx))).sum(axis=1) >= need
                        res = np.where(valid, res, np.nan)
                    out[chunk_r] = res
            else:
                def _worker(chunk_r: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
                    wy = rows_windows(y_vals, group_start, d, chunk_r)
                    wx = rows_windows(x_vals, group_start, d, chunk_r)
                    res = np.asarray(fn(wy, wx), dtype=np.float64)
                    if need > 1:
                        valid = ((~np.isnan(wy)) & (~np.isnan(wx))).sum(axis=1) >= need
                        res = np.where(valid, res, np.nan)
                    return chunk_r, res

                with ThreadPoolExecutor(max_workers=threads) as executor:
                    futures = [executor.submit(_worker, chunk_r) for chunk_r in chunks]
                    for fut in futures:
                        chunk_r, res = fut.result()
                        out[chunk_r] = res

        if order is not None:
            res = out
            out = np.empty(n, dtype=np.float64)
            out[order] = res

        return pl.Series(out, nan_to_null=True)

    return pl.struct([
        y.alias("y"),
        x.alias("x"),
        pl.col(ENTITY_KEY).alias("k"),
    ]).map_batches(_batch, return_dtype=pl.Float64)


def _ts_rank(x: pl.Expr, d, constant: float = 0.0) -> pl.Expr:
    constant = config_number(constant, "ts_rank", "constant")
    d = int(d)
    if d <= 0:
        raise ValueError("Window arguments must be positive")
    v = x.cast(pl.Float64).fill_nan(None)
    rank = v.rolling_rank(d, method="average", min_samples=1)
    n_valid = v.is_not_null().cast(pl.Int64).rolling_sum(d, min_samples=1)
    out = (
        pl.when(v.is_null()).then(None)
        .when(n_valid <= 1).then(0.0)
        .otherwise((rank - 1) / (n_valid - 1))
    )
    full = pl.when(pl.int_range(pl.len()) >= d - 1).then(out).otherwise(None)
    return full.over(ENTITY_KEY) + float(constant)


WINDOWED_OPERATORS: dict[str, Callable[..., pl.Expr]] = {
    "ts_rank": _ts_rank,
}


def _check_k(k) -> int:
    if isinstance(k, (str, pl.Expr)) or k is None:
        config_int(k, "ts_backfill", "k")
    if isinstance(k, bool) or not isinstance(k, (int, float)) or int(k) != k or k < 1:
        raise ValueError(f"k must be a positive integer (k < 1 looks ahead), got {k!r}")
    return int(k)


def _kth_from_end(x: pl.Expr, keep: pl.Expr, d, k: int) -> pl.Expr:
    d = int(d)
    k = _check_k(k)
    if d <= 0:
        raise ValueError("Window arguments must be positive")
    v = x.cast(pl.Float64)
    pos = pl.int_range(pl.len())
    idx = keep.cast(pl.Int64).cum_sum() - k
    gi = pl.when(idx >= 0).then(idx).otherwise(keep.sum())
    picked = v.filter(keep).extend_constant(None, 1).gather(gi)
    picked_pos = pos.filter(keep).extend_constant(None, 1).gather(gi)
    out = (pl.when((pos - picked_pos <= d - 1) & (picked_pos <= pos)).then(picked).otherwise(None)
           .fill_nan(None))
    return out.over(ENTITY_KEY)


def _kth_element(x: pl.Expr, d, k: int, ignore: str = "NaN") -> pl.Expr:
    v = x.cast(pl.Float64)
    keep = v.is_null() | v.is_not_null()
    for token in str(ignore).split():
        if token.lower() == "nan":
            keep = keep & v.is_not_null() & v.is_not_nan().fill_null(False)
        else:
            keep = keep & (v != float(token)).fill_null(True)
    return _kth_from_end(v, keep, d, _check_k(k))


def _last_diff_value(x: pl.Expr, d) -> pl.Expr:
    d = int(d)
    v = x.cast(pl.Float64).fill_nan(None)
    pos = pl.int_range(pl.len())
    ff = v.forward_fill()
    run_start = ff.ne_missing(ff.shift(1))
    last_valid_pos = pl.when(v.is_not_null()).then(pos).otherwise(None).forward_fill()
    prev_value = pl.when(run_start).then(ff.shift(1)).otherwise(None).forward_fill()
    prev_pos = pl.when(run_start).then(last_valid_pos.shift(1)).otherwise(None).forward_fill()
    out = pl.when(v.is_not_null() & (pos - prev_pos <= d)).then(prev_value).otherwise(None)
    return out.over(ENTITY_KEY)


def _ts_backfill_fill(x: pl.Expr, d, k: int) -> pl.Expr:
    v = x.cast(pl.Float64)
    return _kth_from_end(v, v.is_not_null() & v.is_not_nan().fill_null(False), d, _check_k(k))


def _ts_backfill_unbounded(values: np.ndarray, k: int) -> np.ndarray:
    valid_mask = ~np.isnan(values)
    valid_vals = values[valid_mask]
    csum = np.cumsum(valid_mask)
    c_before = np.concatenate(([0], csum[:-1])) if len(values) else csum
    pick_pos = c_before - int(k)
    ok = pick_pos >= 0
    out = np.full(len(values), np.nan, dtype="float64")
    out[ok] = valid_vals[pick_pos[ok]]
    return out


def _ts_backfill_unbounded_segmented(
    values: np.ndarray, group_start: np.ndarray, k: int
) -> np.ndarray:
    n = len(values)
    if n == 0:
        return np.empty(0, dtype=np.float64)

    is_new = np.empty(n, dtype=bool)
    is_new[0] = True
    is_new[1:] = group_start[1:] != group_start[:-1]
    starts = np.flatnonzero(is_new)
    lengths = np.diff(np.append(starts, n))

    seg_id = np.repeat(np.arange(len(starts)), lengths)
    valid_mask = ~np.isnan(values)
    valid_indices = np.flatnonzero(valid_mask)
    if len(valid_indices) == 0:
        return np.full(n, np.nan, dtype=np.float64)

    valid_vals = values[valid_indices]
    valid_seg_ids = seg_id[valid_indices]
    seg_valid_counts = np.bincount(valid_seg_ids, minlength=len(starts))
    seg_valid_starts = np.cumsum(np.concatenate(([0], seg_valid_counts[:-1])))

    csum_all = np.cumsum(valid_mask)
    csum_before_all = np.concatenate(([0], csum_all[:-1]))
    c_before = csum_before_all - csum_before_all[group_start]

    pick_pos = c_before - int(k)
    ok = pick_pos >= 0
    out = np.full(n, np.nan, dtype=np.float64)

    target_idx = seg_valid_starts[seg_id[ok]] + pick_pos[ok]
    out[ok] = valid_vals[target_idx]
    return out


def _ts_backfill_unbounded_expr(x: pl.Expr, k: int) -> pl.Expr:
    k = int(k)

    def _batch(series: pl.Series) -> pl.Series:
        n = len(series)
        if n == 0:
            return pl.Series(dtype=pl.Float64)
        values = series.struct.field("v").to_numpy(allow_copy=True)
        if values.dtype != np.float64:
            values = values.astype(np.float64, copy=False)
        ids = series.struct.field("k").to_numpy(allow_copy=True)
        try:
            group_start = segment_starts(ids)
            order = None
        except EvaluationError:
            order = np.argsort(ids, kind="stable")
            ids = ids[order]
            values = values[order]
            group_start = segment_starts(ids)

        out = _ts_backfill_unbounded_segmented(values, group_start, k)

        if order is not None:
            res = out
            out = np.empty(n, dtype=np.float64)
            out[order] = res

        return pl.Series(out, nan_to_null=True)

    return pl.struct([
        x.alias("v"),
        pl.col(ENTITY_KEY).alias("k"),
    ]).map_batches(_batch, return_dtype=pl.Float64)


WINDOWED_OPERATORS.update({
    "ts_product": lambda x, d: rolling_apply(
        x, d, lambda w: np.nanprod(w, axis=1), min_samples=1, require_full_length=True),

    "ts_arg_max": lambda x, d: rolling_apply(
        x, d, lambda w: (w.shape[1] - 1 - np.argmax(np.nan_to_num(w, nan=-np.inf), axis=1)).astype("float64"),
        min_samples=1, require_full_length=True),
    "ts_arg_min": lambda x, d: rolling_apply(
        x, d, lambda w: (w.shape[1] - 1 - np.argmin(np.nan_to_num(w, nan=np.inf), axis=1)).astype("float64"),
        min_samples=1, require_full_length=True),

    "kth_element": lambda x, d, k, ignore="NaN": _kth_element(x, d, k, ignore),
    "last_diff_value": lambda x, d: _last_diff_value(x, d),

    "ts_backfill": lambda x, lookback, k=1: pl.coalesce(
        x,
        _ts_backfill_fill(x, lookback, k)
        if _check_k(k) == 1 else _ts_backfill_unbounded_expr(x, _check_k(k)),
    ),
})

