from bisect import bisect_left, bisect_right
import csv
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

CUTOFF_ET = time(9, 0)
ET_ZONE = ZoneInfo("America/New_York")


class SessionCalendar:
    def __init__(
        self,
        start_date: date,
        end_date: date,
        closures: set[tuple[str, date]],
    ) -> None:
        self.start_date = start_date
        self.end_date = end_date
        self._closures = closures

        nyse_closed = {d for (cal, d) in closures if cal == "NYSE"}
        sessions: list[date] = []
        curr = start_date
        one_day = timedelta(days=1)
        while curr <= end_date:
            if curr.weekday() < 5 and curr not in nyse_closed:
                sessions.append(curr)
            curr += one_day
        self._sessions_list = sessions
        self._sessions_set = set(sessions)

    @classmethod
    def from_seed(cls, path: Path) -> "SessionCalendar":
        closures: set[tuple[str, date]] = set()
        max_year = 1990
        with open(path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                cal = row["calendar"].strip().upper()
                d = date.fromisoformat(row["closed_date"].strip())
                closures.add((cal, d))
                if d.year > max_year:
                    max_year = d.year

        start_date = date(1990, 1, 1)
        end_date = date(max_year, 12, 31)
        return cls(start_date=start_date, end_date=end_date, closures=closures)

    def _validate_date(self, d: date) -> None:
        if d < self.start_date or d > self.end_date:
            raise ValueError(f"Date {d} is out of calendar range [{self.start_date}, {self.end_date}]")

    def is_session(self, d: date) -> bool:
        self._validate_date(d)
        return d in self._sessions_set

    def prev_session(self, d: date) -> date:
        self._validate_date(d)
        idx = bisect_left(self._sessions_list, d)
        if idx == 0:
            raise ValueError(f"No previous session for {d} within calendar range [{self.start_date}, {self.end_date}]")
        return self._sessions_list[idx - 1]

    def is_business_day(self, calendar: str, d: date) -> bool:
        self._validate_date(d)
        if d.weekday() >= 5:
            return False
        return (calendar.strip().upper(), d) not in self._closures

    def next_business_day(self, calendar: str, d: date) -> date:
        self._validate_date(d)
        cal_upper = calendar.strip().upper()
        curr = d + timedelta(days=1)
        one_day = timedelta(days=1)
        while curr <= self.end_date:
            if self.is_business_day(cal_upper, curr):
                return curr
            curr += one_day
        raise ValueError(f"No next business day for {d} in calendar {calendar} within range [{self.start_date}, {self.end_date}]")

    def sessions_between(self, a: date, b: date) -> int:
        self._validate_date(a)
        self._validate_date(b)
        idx_b = bisect_right(self._sessions_list, b)
        idx_a = bisect_right(self._sessions_list, a)
        return idx_b - idx_a


def l2_known_from(published_at: datetime, cal: SessionCalendar) -> date:
    if published_at.tzinfo is None or published_at.tzinfo.utcoffset(published_at) is None:
        raise ValueError("published_at must have a timezone (cannot be naive)")

    ts_et = published_at.astimezone(ET_ZONE)
    d = ts_et.date()
    t = ts_et.time()

    if cal.is_session(d) and t >= CUTOFF_ET:
        return d
    return cal.prev_session(d)
