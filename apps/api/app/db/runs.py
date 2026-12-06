from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime

_COLUMNS = ("r.id, r.alpha_id, r.trigger_type, r.status, r.job_id, "
            "r.started_at, r.ended_at, r.error_msg, r.created_at, "
            "r.updated_at, r.anchor_date, r.portfolio_rule_version, a.user_id, a.settings")

_JOIN = "join research.alpha a on a.id = r.alpha_id"


@dataclass(slots=True)
class RunRow:
    id: int
    alpha_id: int
    trigger_type: str
    status: str
    job_id: uuid.UUID | None
    started_at: datetime | None
    ended_at: datetime | None
    error_msg: str | None
    created_at: datetime
    updated_at: datetime
    anchor_date: date | None = None
    portfolio_rule_version: str | None = None
    user_id: int | None = None
    settings: dict | None = None
    validation_result: dict | None = None

    @property
    def universe(self) -> str:
        if isinstance(self.settings, dict):
            return self.settings.get("universe", "SP500")
        return "SP500"

    @property
    def progress(self) -> int:
        return 100 if self.status == "success" else 0

    @property
    def backtest_start_date(self) -> date:
        if self.anchor_date:
            year = self.anchor_date.year
            if self.trigger_type == "os_validation":
                return date(year - 2, 1, 1)
            return date(year - 7, 1, 1)
        return date(2019, 1, 1)

    @property
    def backtest_end_date(self) -> date:
        if self.anchor_date:
            year = self.anchor_date.year
            if self.trigger_type == "os_validation":
                return self.anchor_date
            return date(year - 3, 12, 31)
        return date(2023, 12, 31)


def _row(rec):
    if rec is None:
        return None
    d = dict(rec)
    import json
    for k in ("settings",):
        if isinstance(d.get(k), str):
            try:
                d[k] = json.loads(d[k])
            except Exception:
                pass
    return RunRow(**d)


async def create_run(conn, *, alpha_id: int, trigger_type: str = "manual",
                     job_id: uuid.UUID | None = None, **kwargs) -> RunRow:
    rec = await conn.fetchrow(
        "insert into alpha_runs (alpha_id, trigger_type, status, job_id) "
        "values ($1, $2, 'queued', $3) "
        "returning id",
        alpha_id, trigger_type, job_id,
    )
    return await get_run(conn, rec["id"])


async def get_run(conn, run_id: int) -> RunRow | None:
    return _row(await conn.fetchrow(
        f"select {_COLUMNS} from alpha_runs r {_JOIN} where r.id = $1", run_id
    ))


async def list_runs(conn, *, user_id: int | None = None, alpha_id: int | None = None,
                    status: str | None = None, skip: int = 0, limit: int = 100) -> list[RunRow]:
    clauses: list[str] = []
    values: list = []
    if user_id is not None:
        values.append(user_id)
        clauses.append(f"a.user_id = ${len(values)}")
    if alpha_id is not None:
        values.append(alpha_id)
        clauses.append(f"a.id = ${len(values)}")
    if status:
        values.append(status)
        clauses.append(f"r.status = ${len(values)}")
    where = ("where " + " and ".join(clauses)) if clauses else ""
    values.extend([skip, limit])
    recs = await conn.fetch(
        f"select {_COLUMNS} from alpha_runs r {_JOIN} {where} "
        f"order by r.created_at desc, r.id desc offset ${len(values) - 1} limit ${len(values)}",
        *values,
    )
    return [_row(r) for r in recs]


async def count_runs(conn, *, user_id: int | None = None, alpha_id: int | None = None,
                     status: str | None = None) -> int:
    clauses: list[str] = []
    values: list = []
    if user_id is not None:
        values.append(user_id)
        clauses.append(f"a.user_id = ${len(values)}")
    if alpha_id is not None:
        values.append(alpha_id)
        clauses.append(f"a.id = ${len(values)}")
    if status:
        values.append(status)
        clauses.append(f"r.status = ${len(values)}")
    where = ("where " + " and ".join(clauses)) if clauses else ""
    return await conn.fetchval(
        "select count(*) from alpha_runs r " + _JOIN + " " + where, *values
    )


async def set_status(conn, run_id: int, status: str,
                     error_msg: str | None = None) -> RunRow | None:
    await conn.execute(
        "update alpha_runs set status = $1, error_msg = $2, updated_at = now(), "
        "started_at = case when $1 = 'running' then now() else started_at end, "
        "ended_at = case when $1 in ('success','failed','cancelled') then now() else ended_at end "
        "where id = $3",
        status, error_msg, run_id,
    )
    return await get_run(conn, run_id)


async def latest_run_by_trigger(conn, alpha_id: int, trigger_type: str) -> RunRow | None:
    return _row(await conn.fetchrow(
        f"select {_COLUMNS} from alpha_runs r {_JOIN} "
        "where r.alpha_id = $1 and r.trigger_type = $2 "
        "order by r.created_at desc, r.id desc limit 1",
        alpha_id, trigger_type,
    ))
