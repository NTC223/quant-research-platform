from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl

from alpha_engine.entity import ENTITY_KEY
from operator_accuracy.panel import Panel


def profile(panel: Panel, name: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    frame = panel.frame
    
    nan_frac: dict[str, float] = {}
    for col_name in ("x", "y"):
        if col_name in frame.columns:
            arr = panel.col(col_name)
            nan_frac[col_name] = float(np.isnan(arr).mean()) if len(arr) > 0 else 0.0

    group_sizes: dict[str, int] = {}
    if "g" in frame.columns:
        grp_df = (
            frame.select([ENTITY_KEY, "g"])
            .unique()
            .group_by("g")
            .agg(pl.len().alias("count"))
        )
        group_sizes = {str(row["g"]): int(row["count"]) for row in grp_df.iter_rows(named=True)}

    prof: dict[str, Any] = {
        "scenario": name,
        "n_rows": panel.n_rows,
        "n_symbols": int(frame[ENTITY_KEY].n_unique()),
        "n_dates": int(frame["date"].n_unique()),
        "date_min": frame["date"].min(),
        "date_max": frame["date"].max(),
        "nan_frac": nan_frac,
        "group_sizes": group_sizes,
    }

    if extra:
        prof.update(extra)

    return prof
