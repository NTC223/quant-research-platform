from __future__ import annotations

import argparse
import csv
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pandas_market_calendars as mcal


def get_fed_holidays(year: int) -> list[date]:
    holidays: list[date] = []

    def add_fixed(m: int, d: int) -> None:
        dt = date(year, m, d)
        w = dt.weekday()
        if w == 6:
            holidays.append(dt + timedelta(days=1))
        elif w < 5:
            holidays.append(dt)

    def nth_weekday(month: int, target_weekday: int, n: int) -> date:
        first = date(year, month, 1)
        offset = (target_weekday - first.weekday()) % 7
        return date(year, month, 1 + offset + (n - 1) * 7)

    def last_weekday(month: int, day: int, target_weekday: int) -> date:
        dt = date(year, month, day)
        offset = (dt.weekday() - target_weekday) % 7
        return dt - timedelta(days=offset)

    add_fixed(1, 1)

    if year >= 1986:
        holidays.append(nth_weekday(1, 0, 3))

    holidays.append(nth_weekday(2, 0, 3))

    holidays.append(last_weekday(5, 31, 0))

    if year >= 2021:
        add_fixed(6, 19)

    add_fixed(7, 4)

    holidays.append(nth_weekday(9, 0, 1))

    holidays.append(nth_weekday(10, 0, 2))

    add_fixed(11, 11)

    holidays.append(nth_weekday(11, 3, 4))

    add_fixed(12, 25)

    return sorted(holidays)


def get_market_closures(cal_name: str, start_str: str, end_str: str) -> list[str]:
    cal = mcal.get_calendar(cal_name)
    valid = set(cal.valid_days(start_date=start_str, end_date=end_str).strftime("%Y-%m-%d"))
    weekdays = pd.bdate_range(start=start_str, end=end_str)
    return [d.strftime("%Y-%m-%d") for d in weekdays if d.strftime("%Y-%m-%d") not in valid]


def main(out: Path, last_year: int = date.today().year + 2) -> None:
    start_str = "1990-01-01"
    end_str = f"{last_year}-12-31"

    rows: list[tuple[str, str]] = []

    for d_str in get_market_closures("NYSE", start_str, end_str):
        rows.append(("NYSE", d_str))

    for d_str in get_market_closures("SIFMAUS", start_str, end_str):
        rows.append(("SIFMA", d_str))

    start_date = date.fromisoformat(start_str)
    end_date = date.fromisoformat(end_str)
    for y in range(1990, last_year + 1):
        for dt in get_fed_holidays(y):
            if start_date <= dt <= end_date:
                rows.append(("FED", dt.isoformat()))

    rows.sort(key=lambda r: (r[1], r[0]))

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["calendar", "closed_date"])
        writer.writerows(rows)

    print(f"Generated {len(rows)} records into {out} (horizon: {start_str} to {end_str})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sinh seed lịch thị trường tĩnh.")
    parser.add_argument("--out", type=Path, required=True, help="Đường dẫn file seed CSV đầu ra")
    parser.add_argument(
        "--last-year",
        type=int,
        default=date.today().year + 2,
        help="Năm cuối (mặc định năm hiện tại + 2)",
    )
    args = parser.parse_args()
    main(out=args.out, last_year=args.last_year)
