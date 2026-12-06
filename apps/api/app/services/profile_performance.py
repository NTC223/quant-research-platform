from __future__ import annotations

from datetime import date, timedelta

SUMMARY_KEYS = (
    "displayed_period", "yesterday", "current_period", "previous_period", "year_to_date", "total",
)


def _count(by_day: dict[date, int], start: date, end: date) -> int:
    return sum(n for d, n in by_day.items() if start <= d <= end)


def summarize(
    by_day: dict[date, int], *, today: date, frm: date, to: date, since: date,
) -> list[tuple[str, date, date, int]]:
    first_of_month = today.replace(day=1)
    last_of_prev_month = first_of_month - timedelta(days=1)
    ranges = {
        "displayed_period": (frm, to),
        "yesterday": (today - timedelta(days=1), today - timedelta(days=1)),
        "current_period": (first_of_month, today),
        "previous_period": (last_of_prev_month.replace(day=1), last_of_prev_month),
        "year_to_date": (today.replace(month=1, day=1), today),
        "total": (since, today),
    }
    return [(k, ranges[k][0], ranges[k][1], _count(by_day, *ranges[k])) for k in SUMMARY_KEYS]
