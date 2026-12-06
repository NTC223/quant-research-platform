from __future__ import annotations

from itertools import accumulate

from app.services.result_writer import BOOK_SIZE_DEFAULT

__all__ = ["BOOK_SIZE_DEFAULT", "compute_drawdown"]


def compute_drawdown(daily_pnl: list[float], book_size: float = BOOK_SIZE_DEFAULT) -> float:
    if not daily_pnl:
        return 0.0

    equity = list(accumulate(daily_pnl, initial=book_size))

    running_max = equity[1]
    worst = 0.0
    for value in equity[1:]:
        running_max = max(running_max, value)
        worst = min(worst, value - running_max)

    return worst / (0.5 * book_size)

