from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
import polars as pl

from alpha_engine.entity import ENTITY_KEY

CANONICAL_NUMERIC: tuple[str, ...] = ("x", "y", "x_t")
CANONICAL_GROUP: str = "g"
UNIVERSE: str = "in_universe"


@dataclass
class Panel:
    frame: pl.DataFrame

    def col(self, name: str) -> np.ndarray:
        series = self.frame[name]
        if series.dtype == pl.Boolean:
            return series.to_numpy()
        if series.dtype == pl.String:
            return np.array(series.to_list(), dtype=object)
        if series.dtype != pl.Float64:
            series = series.cast(pl.Float64)
        return series.to_numpy()

    def by_symbol(self) -> list[np.ndarray]:
        grouped = (
            self.frame.with_row_index("row_nr")
            .group_by(ENTITY_KEY, maintain_order=True)
            .agg(pl.col("row_nr"))
        )
        return [np.asarray(indices, dtype=np.int64) for indices in grouped["row_nr"].to_list()]

    def by_date(self) -> list[np.ndarray]:
        grouped = (
            self.frame.with_row_index("row_nr")
            .sort("date")
            .group_by("date", maintain_order=True)
            .agg(pl.col("row_nr"))
        )
        return [np.asarray(indices, dtype=np.int64) for indices in grouped["row_nr"].to_list()]

    def row_in_symbol(self) -> np.ndarray:
        expr = pl.int_range(0, pl.len()).over(ENTITY_KEY).cast(pl.Int64)
        return self.frame.select(expr).to_series().to_numpy()

    @property
    def n_rows(self) -> int:
        return len(self.frame)


def make_panel(frame: pl.DataFrame) -> Panel:
    sorted_df = frame.sort([ENTITY_KEY, "date"])
    
    row_idx_expr = pl.int_range(0, pl.len()).over(ENTITY_KEY).cast(pl.Float64)
    
    transforms: list[pl.Expr] = []
    
    if UNIVERSE not in sorted_df.columns:
        transforms.append(pl.lit(True).alias(UNIVERSE))
    elif sorted_df.schema[UNIVERSE] != pl.Boolean:
        transforms.append(pl.col(UNIVERSE).cast(pl.Boolean))
        
    if "x_t" not in sorted_df.columns:
        transforms.append(row_idx_expr.alias("x_t"))
    elif sorted_df.schema["x_t"] != pl.Float64:
        transforms.append(pl.col("x_t").cast(pl.Float64))
        
    for num_col in ("x", "y"):
        if num_col in sorted_df.columns and sorted_df.schema[num_col] != pl.Float64:
            transforms.append(pl.col(num_col).cast(pl.Float64))
            
    if transforms:
        sorted_df = sorted_df.with_columns(transforms)
        
    return Panel(frame=sorted_df)
