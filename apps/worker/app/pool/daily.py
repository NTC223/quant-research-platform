from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DailyPoint:
    daily_pnl: float
    turnover: float
    holdings: dict[str, float]


def compute_daily_point(
    weights_today: dict[str, float],
    weights_yesterday: dict[str, float] | None,
    returns_today: dict[str, float],
    exec_today: dict[str, float] | None = None,
) -> DailyPoint:
    if weights_yesterday is None:
        turnover = sum(abs(w) for w in weights_today.values())
        return DailyPoint(daily_pnl=0.0, turnover=turnover, holdings=dict(weights_today))

    daily_pnl = sum(w * returns_today.get(symbol, 0.0) for symbol, w in weights_yesterday.items())

    symbols = set(weights_today) | set(weights_yesterday)
    if exec_today is not None:
        daily_pnl += sum(
            (weights_today.get(s, 0.0) - weights_yesterday.get(s, 0.0)) * exec_today.get(s, 0.0)
            for s in symbols
        )

    turnover = sum(
        abs(weights_today.get(s, 0.0) - weights_yesterday.get(s, 0.0)) for s in symbols
    )

    return DailyPoint(daily_pnl=daily_pnl, turnover=turnover, holdings=dict(weights_today))

