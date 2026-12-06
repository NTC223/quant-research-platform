from __future__ import annotations

from typing import Callable

import numpy as np

from operator_accuracy.panel import Panel


def sliding(values: np.ndarray, d: int) -> np.ndarray:
    if d <= 0:
        raise ValueError(f"Độ rộng cửa sổ d phải dương, nhận được: {d}")
    v = np.asarray(values, dtype=np.float64)
    n = len(v)
    if n == 0:
        return np.empty((0, d), dtype=np.float64)
    padded = np.pad(v, (d - 1, 0), constant_values=np.nan)
    return np.lib.stride_tricks.sliding_window_view(padded, d).copy()


def per_group(
    panel: Panel,
    groups: list[np.ndarray],
    fn: Callable[..., np.ndarray],
    *cols: str,
) -> np.ndarray:
    out = np.full(panel.n_rows, np.nan, dtype=np.float64)
    for idx in groups:
        if len(idx) == 0:
            continue
        args = [panel.col(c)[idx] for c in cols]
        res = fn(*args)
        out[idx] = res
    return out
