from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

_NUMERIC = (
    "sharpe", "margin", "mdd", "hitrate", "returns", "volatility", "turnover",
    "fitness", "subuniverse_sharpe",
)
_JSONB = (
    "daily_returns", "positions", "train_test_metrics",
    "yearly_metrics", "weight_distribution", "is_gate",
)
WRITABLE = frozenset(_NUMERIC + _JSONB)
_COL_LIST = ["run_id"] + list(_NUMERIC) + list(_JSONB) + ["created_at"]
_COLUMNS = ", ".join(_COL_LIST)
_RR_COLUMNS = ", ".join(f"rr.{c}" for c in _COL_LIST)


@dataclass(slots=True)
class RunResultRow:
    run_id: int
    created_at: datetime
    sharpe: float | None = None
    margin: float | None = None
    mdd: float | None = None
    hitrate: float | None = None
    returns: float | None = None
    volatility: float | None = None
    turnover: float | None = None
    daily_returns: dict | None = None
    positions: dict | None = None
    fitness: float | None = None
    subuniverse_sharpe: float | None = None
    train_test_metrics: dict | None = None
    yearly_metrics: dict | None = None
    weight_distribution: dict | None = None
    is_gate: list | dict | None = None
    values: dict[str, Any] = field(default_factory=dict)

    def compute_equity_curve(self, book_size: float = 20_000_000.0) -> dict | None:
        return compute_equity_curve(self, book_size)

    def __getattr__(self, name: str) -> Any:
        try:
            return self.values[name]
        except KeyError as err:
            raise AttributeError(name) from err


def compute_equity_curve(row_or_returns: Any, book_size: float = 20_000_000.0) -> dict | None:
    if hasattr(row_or_returns, "daily_returns"):
        dr = row_or_returns.daily_returns
    elif isinstance(row_or_returns, dict):
        dr = row_or_returns.get("daily_returns")
    else:
        dr = None

    if dr and isinstance(dr, dict) and "values" in dr:
        curr = float(book_size)
        cumsum_vals = []
        for v in dr.get("values", []):
            curr += float(v)
            cumsum_vals.append(curr)
        return {
            "dates": dr.get("dates", []),
            "values": cumsum_vals,
        }
    return None


def _row(rec) -> RunResultRow | None:
    if rec is None:
        return None
    data = dict(rec)
    values = {
        k: (float(v) if isinstance(v, Decimal) else v)
        for k, v in data.items()
        if k not in ("run_id", "created_at")
    }
    return RunResultRow(
        run_id=data["run_id"],
        created_at=data["created_at"],
        sharpe=values.get("sharpe"),
        margin=values.get("margin"),
        mdd=values.get("mdd"),
        hitrate=values.get("hitrate"),
        returns=values.get("returns"),
        volatility=values.get("volatility"),
        turnover=values.get("turnover"),
        daily_returns=values.get("daily_returns"),
        positions=values.get("positions"),
        fitness=values.get("fitness"),
        subuniverse_sharpe=values.get("subuniverse_sharpe"),
        train_test_metrics=values.get("train_test_metrics"),
        yearly_metrics=values.get("yearly_metrics"),
        weight_distribution=values.get("weight_distribution"),
        is_gate=values.get("is_gate"),
        values=values,
    )


async def upsert(conn, *, run_id: int, row: dict[str, Any], **kwargs) -> RunResultRow | None:
    mapped_row = dict(row)
    unknown = set(mapped_row) - WRITABLE
    if unknown:
        raise ValueError(f"cột không nằm trong whitelist: {sorted(unknown)}")
    cols = sorted(mapped_row)
    if not cols:
        res = await conn.fetchrow(
            f"insert into research.run_result (run_id) values ($1) "
            f"on conflict (run_id) do nothing "
            f"returning {_COLUMNS}",
            run_id,
        )
        return _row(res)

    placeholders = ", ".join(f"${i}" for i in range(2, len(cols) + 2))
    updates = ", ".join(f"{c} = excluded.{c}" for c in cols)
    res = await conn.fetchrow(
        f"insert into research.run_result (run_id, {', '.join(cols)}) "
        f"values ($1, {placeholders}) "
        f"on conflict (run_id) do update set {updates} "
        f"returning {_COLUMNS}",
        run_id, *[mapped_row[c] for c in cols],
    )
    return _row(res)


upsert_result = upsert


async def get_by_run(conn, run_id: int) -> RunResultRow | None:
    return _row(await conn.fetchrow(
        f"select {_COLUMNS} from research.run_result where run_id = $1", run_id
    ))


async def latest_metrics_for_alpha(conn, alpha_id: int) -> RunResultRow | None:
    return _row(await conn.fetchrow(
        f"select {_RR_COLUMNS} from research.run_result rr "
        "join research.alpha_runs r on r.id = rr.run_id "
        "where r.alpha_id = $1 "
        "order by r.created_at desc, r.id desc limit 1",
        alpha_id,
    ))
