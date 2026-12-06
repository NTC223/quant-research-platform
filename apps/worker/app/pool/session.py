from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from common.publication_calendar import ET_ZONE, SessionCalendar

GIO_BAT_DAU = dt.time(17, 30)
GIO_CHOT = dt.time(9, 5)
HAN = dt.time(9, 30)


def _resolve_default_calendar_seed(file: Path | str | None = None) -> Path:
    env_path = os.environ.get("CALENDAR_SEED_PATH")
    if env_path:
        p = Path(env_path)
        if p.exists():
            return p

    base = Path(file).resolve() if file is not None else Path(__file__).resolve()
    for parent in base.parents:
        repo_seed = parent / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv"
        if repo_seed.exists():
            return repo_seed

    workspace_seed = Path("/workspace/analytics/dbt/seeds/seed_market_calendar.csv")
    if workspace_seed.exists():
        return workspace_seed

    if env_path:
        return Path(env_path)
    return workspace_seed


DEFAULT_CALENDAR_SEED_PATH = _resolve_default_calendar_seed()


def get_calendar(seed_path: Path | str | None = None) -> SessionCalendar:
    if seed_path is not None:
        p = Path(seed_path)
    elif os.environ.get("CALENDAR_SEED_PATH"):
        p = _resolve_default_calendar_seed()
    else:
        p = DEFAULT_CALENDAR_SEED_PATH

    if not p.exists():
        tried = [
            f"CALENDAR_SEED_PATH (giá trị hiện tại: {os.environ.get('CALENDAR_SEED_PATH')!r})",
            "duyệt các cấp thư mục cha (tìm analytics/dbt/seeds/seed_market_calendar.csv)",
            "/workspace/analytics/dbt/seeds/seed_market_calendar.csv",
        ]
        msg = f"Không tìm thấy file seed lịch thị trường tại '{p}'."
        if seed_path is None:
            msg += f" Các đường dẫn đã thử: {', '.join(tried)}."
        raise FileNotFoundError(msg)

    return SessionCalendar.from_seed(p)


@dataclass(frozen=True)
class Night:
    session_d: dt.date
    target: dt.date


def night_for_build(
    now_et: dt.datetime,
    cal: SessionCalendar | None = None,
) -> Night:
    if cal is None:
        cal = get_calendar()

    if now_et.tzinfo is not None and now_et.tzinfo.utcoffset(now_et) is not None:
        now_et = now_et.astimezone(ET_ZONE)

    now_d = now_et.date()
    now_t = now_et.time()

    if cal.is_session(now_d) and now_t >= GIO_BAT_DAU:
        session_d = now_d
    else:
        session_d = cal.prev_session(now_d)

    target = cal.next_business_day("NYSE", session_d)
    return Night(session_d=session_d, target=target)


def finalize_night(
    today_et: dt.date,
    cal: SessionCalendar | None = None,
) -> Night | None:
    if cal is None:
        cal = get_calendar()

    if isinstance(today_et, dt.datetime):
        if today_et.tzinfo is not None and today_et.tzinfo.utcoffset(today_et) is not None:
            today_et = today_et.astimezone(ET_ZONE).date()
        else:
            today_et = today_et.date()

    if not cal.is_session(today_et):
        return None

    session_d = cal.prev_session(today_et)
    return Night(session_d=session_d, target=today_et)


async def missed_sessions(
    conn,
    today_session: dt.date,
    calendar: SessionCalendar | Any = None,
) -> list[dt.date]:
    if calendar is None:
        calendar = get_calendar()

    last_closed_trade_date = await conn.fetchval(
        "SELECT max(trade_date) FROM pool.night WHERE state = 'closed'"
    )
    if last_closed_trade_date is None:
        return []

    if hasattr(calendar, "_sessions_list"):
        sessions_in_cal = [
            d for d in calendar._sessions_list
            if last_closed_trade_date <= d < today_session
        ]
    else:
        sessions_in_cal = []
        curr = last_closed_trade_date
        while curr < today_session:
            if hasattr(calendar, "is_session") and calendar.is_session(curr):
                sessions_in_cal.append(curr)
            elif hasattr(calendar, "is_business_day") and calendar.is_business_day("NYSE", curr):
                sessions_in_cal.append(curr)
            curr += dt.timedelta(days=1)

    if not sessions_in_cal:
        return []

    existing_rows = await conn.fetch(
        "SELECT session_d FROM pool.night WHERE session_d = ANY($1::date[])",
        sessions_in_cal,
    )
    existing_sessions = {r["session_d"] for r in existing_rows}
    return [d for d in sessions_in_cal if d not in existing_sessions]
