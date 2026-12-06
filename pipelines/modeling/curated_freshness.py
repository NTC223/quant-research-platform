from __future__ import annotations

import csv
from dataclasses import dataclass
import datetime as dt
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

from common.publication_calendar import ET_ZONE, SessionCalendar
import polars as pl
from pipelines.modeling.readiness import (
    DEFAULT_CALENDAR_SEED_PATH,
    DEFAULT_MACRO_SEED_PATH,
    PublicationRule,
    load_rules,
    ready_by_time,
)

if TYPE_CHECKING:
    from pipelines.landing.slots import Slot
    from pipelines.modeling.build_log import BuildRow


def resolve_pinned_ds(latest_dates: dict[str, dt.date | None]) -> dt.date:
    if not latest_dates:
        raise ValueError("resolve_pinned_ds: không có bảng nào để đo")

    empty = sorted(name for name, date in latest_dates.items() if date is None)
    if empty:
        raise ValueError(f"mart rỗng ở snapshot đã ghim: {', '.join(empty)} -- chưa sẵn sàng")

    distinct = {date for date in latest_dates.values()}
    if len(distinct) > 1:
        newest = max(distinct)
        lagging = sorted(
            f"{name}={date.isoformat()}"
            for name, date in latest_dates.items()
            if date != newest
        )
        raise ValueError(
            f"mart lệch ngày ở snapshot đã ghim (mới nhất {newest.isoformat()}): "
            f"{', '.join(lagging)} -- build hỏng, không chạy pool"
        )

    return distinct.pop()


def trading_days_behind(
    ds: dt.date, today: dt.date, trading_days: Iterable[dt.date]
) -> int:
    known = sorted(trading_days)
    in_range = sum(1 for day in known if ds < day < today)

    horizon = max(known[-1], ds) if known else ds
    extrapolated = 0
    day = horizon + dt.timedelta(days=1)
    while day < today:
        if day.weekday() < 5:
            extrapolated += 1
        day += dt.timedelta(days=1)

    return in_range + extrapolated


def assert_fresh(
    ds: dt.date,
    today: dt.date,
    trading_days: Iterable[dt.date],
    max_behind: int,
) -> None:
    behind = trading_days_behind(ds, today, trading_days)
    if behind > max_behind:
        raise ValueError(
            f"mart đang tụt {behind} phiên (ds={ds.isoformat()}, hôm nay={today.isoformat()}, "
            f"ngưỡng={max_behind}) -- modeling không tiến, kiểm tra market_data_modeling"
        )


def assert_macro_content(
    latest_value_dates: dict[str, dt.date | None],
    ds: dt.date,
) -> None:
    if not latest_value_dates:
        raise ValueError(
            "assert_macro_content: không có field nào để đo -- truy vấn hỏng hoặc catalog "
            "macro rỗng, không phải 'mọi thứ ổn'"
        )

    empty = sorted(name for name, date in latest_value_dates.items() if date is None)
    if empty:
        raise ValueError(
            "curated_macro_daily có cột nhưng không có giá trị nào trong toàn snapshot: "
            f"{', '.join(empty)} -- kiểm cửa sổ ngày của treasury_rates/"
            "economic_indicators trong configs/sources/data_sources.yaml"
        )

    current = [name for name, date in latest_value_dates.items() if date >= ds]
    if not current:
        newest = max(latest_value_dates.values())
        detail = ", ".join(
            f"{name}={date.isoformat()}"
            for name, date in sorted(latest_value_dates.items(), key=lambda kv: kv[1])
        )
        raise ValueError(
            f"curated_macro_daily: KHÔNG field macro nào có giá trị tại ds={ds.isoformat()} "
            f"-- mốc mới nhất của cả {len(latest_value_dates)} field chỉ tới "
            f"{newest.isoformat()}, tức nguồn macro đã ngừng chảy, không phải nhịp công bố "
            f"của một series. Chi tiết: {detail}. Kiểm cửa sổ ngày của treasury_rates/"
            "economic_indicators trong configs/sources/data_sources.yaml"
        )


def macro_latest_value_dates(
    table: Any,
    snapshot_id: int | None,
    columns: list[str],
) -> dict[str, dt.date | None]:
    if snapshot_id is None:
        tbl_name = getattr(table, "name", None)
        if callable(tbl_name):
            try:
                tbl_name = tbl_name()
            except Exception:
                tbl_name = str(table)
        if isinstance(tbl_name, (tuple, list)):
            tbl_name = ".".join(tbl_name)
        if not tbl_name:
            tbl_name = getattr(table, "table_name", None) or str(table)
        raise ValueError(f"snapshot_id không được là None cho bảng {tbl_name}")

    if not columns:
        return {}

    scan = table.scan(snapshot_id=snapshot_id, selected_fields=("date", *columns))
    if hasattr(scan, "to_polars"):
        try:
            df = scan.to_polars()
        except Exception:
            if hasattr(scan, "to_arrow"):
                df = pl.from_arrow(scan.to_arrow())
            else:
                raise
    elif hasattr(scan, "to_arrow"):
        df = pl.from_arrow(scan.to_arrow())
    elif isinstance(scan, pl.DataFrame):
        df = scan
    else:
        raise TypeError(f"Không thể chuyển đổi scan kiểu {type(scan)} sang Polars DataFrame")

    if len(df) == 0:
        return {col: None for col in columns}

    exprs = [
        pl.col("date").filter(pl.col(col).is_not_null()).max().alias(col)
        for col in columns
    ]
    res_dict = df.select(exprs).to_dicts()[0]

    out: dict[str, dt.date | None] = {}
    for col in columns:
        val = res_dict.get(col)
        if val is None:
            out[col] = None
        elif isinstance(val, dt.datetime):
            out[col] = val.date()
        elif isinstance(val, dt.date):
            out[col] = val
        elif isinstance(val, str):
            out[col] = dt.date.fromisoformat(val)
        else:
            out[col] = val
    return out


HIGH_PRIORITY_TABLES = frozenset({
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_group_daily",
    "curated_universe_membership",
    "curated.curated_fields_price_daily",
    "curated.curated_fields_vwap_daily",
    "curated.curated_fields_group_daily",
    "curated.curated_universe_membership",
    "price",
    "vwap",
    "group",
    "universe",
})


@dataclass(frozen=True)
class Alert:
    table: str
    expected_session: dt.date | None
    ready_through: dt.date | None
    level: str
    message: str = ""


def family_deadlines(
    slots: list[Slot] | Iterable[Slot],
    family_endpoints: dict[str, frozenset[str]],
    allowance: dict[str, dt.timedelta] | None = None,
    session: dt.date | None = None,
    rules: dict[str, PublicationRule] | None = None,
    cal: SessionCalendar | None = None,
) -> dict[str, dt.datetime]:
    if allowance is None:
        allowance = {}
    if rules is None:
        rules = load_rules()
    if cal is None:
        cal = SessionCalendar.from_seed(DEFAULT_CALENDAR_SEED_PATH)
    if session is None:
        session = cal.current_or_prev_session(dt.datetime.now(ET_ZONE))

    deadlines: dict[str, dt.datetime] = {}
    slots_list = list(slots)

    endpoint_times: dict[str, dt.datetime] = {}

    for ep, rule in rules.items():
        matching_slots = []
        if ep.startswith("fred."):
            series_id = ep.split(".", 1)[1]
            matching_slots = [s for s in slots_list if s.source == "fred" and series_id in s.series]
        else:
            parts = ep.split(".", 1)
            if len(parts) == 2:
                src, ep_name = parts
                matching_slots = [s for s in slots_list if s.source == src and ep_name in s.endpoints]

        slot = matching_slots[0] if matching_slots else None

        earliest_time: dt.datetime | None = None
        start_d = session - dt.timedelta(days=1)
        end_d = session + dt.timedelta(days=7)
        curr_d = start_d
        while curr_d <= end_d:
            if slot is not None:
                tau = dt.datetime.combine(curr_d, slot.run_time_et, tzinfo=ET_ZONE)
            else:
                pub_time = rule.time_et
                pub_dt = dt.datetime.combine(curr_d, pub_time, tzinfo=ET_ZONE)
                tau = pub_dt + dt.timedelta(minutes=15)

            try:
                rt = ready_by_time(rule, tau, cal)
                if rt >= session:
                    if earliest_time is None or tau < earliest_time:
                        earliest_time = tau
            except Exception:
                pass
            curr_d += dt.timedelta(days=1)

        if earliest_time is not None:
            endpoint_times[ep] = earliest_time

    for tbl, eps in family_endpoints.items():
        valid_eps = [ep for ep in eps if ep in endpoint_times]
        if not valid_eps:
            continue
        last_slot = max(endpoint_times[ep] for ep in valid_eps)

        short_tbl = tbl.split(".")[-1]
        tbl_allowance = (
            allowance.get(tbl)
            or allowance.get(short_tbl)
            or (dt.timedelta(minutes=30) if "macro" in short_tbl else dt.timedelta(minutes=60))
        )
        deadlines[tbl] = last_slot + tbl_allowance

    return deadlines


def overdue(
    build_row: BuildRow | None,
    deadlines: dict[str, dt.datetime],
    now: dt.datetime | None = None,
    expected_session: dt.date | None = None,
    cal: SessionCalendar | None = None,
) -> list[Alert]:
    if now is None:
        now = dt.datetime.now(ET_ZONE)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=ET_ZONE)

    alerts: list[Alert] = []

    for tbl, deadline in deadlines.items():
        dl_et = deadline if deadline.tzinfo else deadline.replace(tzinfo=ET_ZONE)
        if now > dl_et:
            if expected_session is not None:
                exp_session = expected_session
            else:
                if cal is None:
                    try:
                        cal = SessionCalendar.from_seed(DEFAULT_CALENDAR_SEED_PATH)
                    except Exception:
                        cal = None
                if cal is not None and dl_et.time() < dt.time(12, 0):
                    exp_session = cal.prev_session(dl_et.date())
                elif dl_et.time() < dt.time(12, 0):
                    exp_session = dl_et.date() - dt.timedelta(days=1)
                else:
                    exp_session = dl_et.date()

            actual_ready: dt.date | None = None
            if build_row is not None and build_row.ready_through:
                short_tbl = tbl.split(".")[-1]
                qualified_tbl = f"curated.{short_tbl}"
                actual_ready = (
                    build_row.ready_through.get(tbl)
                    or build_row.ready_through.get(short_tbl)
                    or build_row.ready_through.get(qualified_tbl)
                )

            if actual_ready is None or actual_ready < exp_session:
                short_tbl = tbl.split(".")[-1]
                is_high = (
                    tbl in HIGH_PRIORITY_TABLES
                    or short_tbl in HIGH_PRIORITY_TABLES
                    or any(k in short_tbl for k in ("price", "vwap", "group", "universe"))
                )
                level = "high" if is_high else "normal"
                alerts.append(
                    Alert(
                        table=tbl,
                        expected_session=exp_session,
                        ready_through=actual_ready,
                        level=level,
                        message=f"{tbl} overdue: ready_through={actual_ready} < expected={exp_session} (deadline={dl_et.isoformat()})",
                    )
                )

    return alerts


def stale_series(
    macro_rows: dict[str, dt.date | None],
    today: dt.date | None = None,
    macro_seed_rows: Iterable[dict[str, Any]] | Path | str | None = None,
) -> list[Alert]:
    if today is None:
        today = dt.date.today()

    if macro_seed_rows is None:
        macro_seed_rows = DEFAULT_MACRO_SEED_PATH

    seed_list: list[dict[str, Any]] = []
    if isinstance(macro_seed_rows, (str, Path)):
        p = Path(macro_seed_rows)
        if not p.is_file():
            fallback = Path("/workspace/analytics/dbt/seeds/seed_macro_series.csv")
            if fallback.is_file():
                p = fallback
        if p.is_file():
            with open(p, mode="r", encoding="utf-8") as f:
                seed_list = list(csv.DictReader(f))
    elif isinstance(macro_seed_rows, Iterable):
        seed_list = list(macro_seed_rows)

    by_series_id: dict[str, dict[str, Any]] = {}
    by_field_name: dict[str, dict[str, Any]] = {}
    for r in seed_list:
        sid = r.get("series_id", "").strip()
        fn = r.get("field_name", "").strip()
        if sid:
            by_series_id[sid] = r
        if fn:
            by_field_name[fn] = r

    alerts: list[Alert] = []

    for key, max_obs_date in macro_rows.items():
        row = by_series_id.get(key) or by_field_name.get(key) or {}
        frequency = row.get("frequency", "").strip().lower()
        revisable = str(row.get("revisable", "")).strip().lower() in ("true", "1", "yes")

        if frequency == "daily" and not revisable:
            continue

        stale_days_raw = str(row.get("stale_after_days", "")).strip()
        if stale_days_raw.isdigit():
            threshold = int(stale_days_raw)
        else:
            if frequency == "weekly":
                threshold = 14
            elif frequency == "monthly":
                threshold = 60
            elif frequency == "quarterly":
                threshold = 180
            else:
                lag_raw = str(row.get("publication_lag_days", "")).strip()
                threshold = max(int(lag_raw) * 2, 14) if lag_raw.isdigit() else 14

        if max_obs_date is None:
            alerts.append(
                Alert(
                    table=key,
                    expected_session=today,
                    ready_through=None,
                    level="normal",
                    message=f"{key} không có giá trị nào trong bảng",
                )
            )
        else:
            days_old = (today - max_obs_date).days
            if days_old > threshold:
                alerts.append(
                    Alert(
                        table=key,
                        expected_session=today,
                        ready_through=max_obs_date,
                        level="normal",
                        message=f"{key} cũ hơn {threshold} ngày ({days_old} ngày, mốc cuối {max_obs_date.isoformat()})",
                    )
                )

    return alerts

