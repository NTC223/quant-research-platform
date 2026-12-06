from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

_FROM = (
    "from research.alpha_health h "
    "join research.alpha_runs r on r.id = h.run_id "
    "join research.alpha a on a.id = r.alpha_id "
    "join auth.users u on u.id = a.user_id"
)

_SORT_COLUMNS = {
    "ram": "h.ram_usage_mb",
    "cpu": "h.cpu_seconds",
    "wall": "h.wall_seconds",
    "recorded_at": "h.recorded_at",
}

_GROUPS = {
    "user": ("u.id::text", "u.username"),
    "alpha": ("a.id::text", "a.name"),
    "trigger_type": ("r.trigger_type", "r.trigger_type"),
}


@dataclass(slots=True)
class ResourceRunRow:
    run_id: int
    alpha_id: int
    user_id: int
    username: str
    trigger_type: str
    run_status: str
    outcome: str | None
    cpu_seconds: float | None
    wall_seconds: float | None
    cpu_usage_pct: float | None
    ram_usage_mb: float | None
    worker_id: str | None
    recorded_at: datetime


@dataclass(slots=True)
class ResourceSummaryRow:
    key: str
    label: str
    run_count: int
    cpu_seconds_total: float | None
    wall_seconds_total: float | None
    ram_mb_p50: float | None
    ram_mb_p95: float | None
    ram_mb_max: float | None
    oom_count: int
    timeout_count: int


def _f(v: Decimal | float | None) -> float | None:
    return None if v is None else float(v)


async def list_runs(
    conn,
    *,
    date_from: date,
    date_to: date,
    user_id: int | None,
    alpha_id: int | None,
    trigger_type: str | None,
    outcome: str | None,
    sort: Literal["ram", "cpu", "wall", "recorded_at"],
    page: int,
    size: int,
) -> tuple[list[ResourceRunRow], int]:
    values: list = [date_from, date_to + timedelta(days=1)]
    clauses = ["h.recorded_at >= $1::date", "h.recorded_at < $2::date"]
    for sql, val in (
        ("a.user_id = ${}", user_id),
        ("r.alpha_id = ${}", alpha_id),
        ("r.trigger_type = ${}", trigger_type),
        ("h.outcome = ${}", outcome),
    ):
        if val is not None:
            values.append(val)
            clauses.append(sql.format(len(values)))
    where_sql = " where " + " and ".join(clauses)

    total = await conn.fetchval(f"select count(*) {_FROM}{where_sql}", *values)

    col = _SORT_COLUMNS[sort]
    n = len(values)
    rows = await conn.fetch(
        "select h.run_id, r.alpha_id, a.user_id, u.username, r.trigger_type, "
        "r.status as run_status, h.outcome, h.cpu_seconds, h.wall_seconds, "
        "h.cpu_usage_pct, h.ram_usage_mb, h.worker_id, h.recorded_at "
        f"{_FROM}{where_sql} "
        f"order by {col} desc nulls last, h.run_id desc "
        f"limit ${n + 1} offset ${n + 2}",
        *values, size, (page - 1) * size,
    )
    items = [
        ResourceRunRow(
            run_id=r["run_id"], alpha_id=r["alpha_id"], user_id=r["user_id"],
            username=r["username"], trigger_type=r["trigger_type"],
            run_status=r["run_status"], outcome=r["outcome"],
            cpu_seconds=_f(r["cpu_seconds"]), wall_seconds=_f(r["wall_seconds"]),
            cpu_usage_pct=_f(r["cpu_usage_pct"]), ram_usage_mb=_f(r["ram_usage_mb"]),
            worker_id=r["worker_id"], recorded_at=r["recorded_at"],
        )
        for r in rows
    ]
    return items, int(total)


async def summarize(
    conn,
    *,
    date_from: date,
    date_to: date,
    group_by: Literal["user", "alpha", "trigger_type"],
    limit: int,
) -> list[ResourceSummaryRow]:
    key_expr, label_expr = _GROUPS[group_by]
    rows = await conn.fetch(
        f"select {key_expr} as key, {label_expr} as label, "
        "count(*) as run_count, "
        "sum(h.cpu_seconds) as cpu_seconds_total, "
        "sum(h.wall_seconds) as wall_seconds_total, "
        "percentile_cont(0.5) within group (order by h.ram_usage_mb) "
        "  filter (where h.ram_usage_mb is not null) as ram_mb_p50, "
        "percentile_cont(0.95) within group (order by h.ram_usage_mb) "
        "  filter (where h.ram_usage_mb is not null) as ram_mb_p95, "
        "max(h.ram_usage_mb) as ram_mb_max, "
        "count(*) filter (where h.outcome = 'oom') as oom_count, "
        "count(*) filter (where h.outcome = 'timeout') as timeout_count "
        f"{_FROM} "
        "where h.recorded_at >= $1::date and h.recorded_at < $2::date "
        f"group by {key_expr}, {label_expr} "
        "order by cpu_seconds_total desc nulls last, key "
        "limit $3",
        date_from, date_to + timedelta(days=1), limit,
    )
    return [
        ResourceSummaryRow(
            key=r["key"], label=r["label"], run_count=r["run_count"],
            cpu_seconds_total=_f(r["cpu_seconds_total"]),
            wall_seconds_total=_f(r["wall_seconds_total"]),
            ram_mb_p50=_f(r["ram_mb_p50"]), ram_mb_p95=_f(r["ram_mb_p95"]),
            ram_mb_max=_f(r["ram_mb_max"]),
            oom_count=r["oom_count"], timeout_count=r["timeout_count"],
        )
        for r in rows
    ]
