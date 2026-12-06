from __future__ import annotations

import math
import statistics

from app.services.annualization import TRADING_DAYS_PER_YEAR


def trailing_sharpe(
    daily_pnl: list[float], window: int, min_periods: int | None = None
) -> float | None:
    need = window if min_periods is None else min_periods
    if len(daily_pnl) < need:
        return None
    sample = daily_pnl[-window:]
    if len(sample) < 2:
        return None
    sd = statistics.stdev(sample)
    if sd == 0.0:
        return None
    return (statistics.fmean(sample) / sd) * math.sqrt(TRADING_DAYS_PER_YEAR)
