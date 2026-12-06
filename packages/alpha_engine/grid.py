from __future__ import annotations

import datetime as dt
from typing import Sequence

import polars as pl
from .entity import ENTITY_KEY


def build_grid(
    trading_days: Sequence[dt.date],
    symbols: Sequence[str],
    frame: pl.DataFrame,
) -> pl.DataFrame:
    spine = pl.DataFrame({ENTITY_KEY: symbols}).join(
        pl.DataFrame({"date": trading_days}), how="cross"
    )
    return spine.join(frame, on=[ENTITY_KEY, "date"], how="left").sort([ENTITY_KEY, "date"])
