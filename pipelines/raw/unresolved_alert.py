from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

DEFAULT_MAX_SHARE = 0.05
MAX_SHARE_BY_TABLE = {"raw_sharadar_holdings_ticker": 0.80}
MIN_ROWS = 50


@dataclass(frozen=True)
class UnresolvedAlert:
    target_table: str
    rows_unresolved: int
    rows_delivered: int
    share: float
    max_share: float


def unresolved_alerts(rows: Iterable[dict[str, Any]], run_date: dt.date, slot_id: str) -> list[UnresolvedAlert]:
    alerts = []
    for row in rows:
        if row["run_date"] != run_date or row["slot_id"] != slot_id:
            continue
        delivered, unresolved = int(row["rows_delivered"] or 0), int(row["rows_unresolved"] or 0)
        if unresolved < MIN_ROWS or delivered == 0:
            continue
        table = row["target_table"]
        max_share = MAX_SHARE_BY_TABLE.get(table.split(".")[-1], DEFAULT_MAX_SHARE)
        share = unresolved / delivered
        if share > max_share:
            alerts.append(UnresolvedAlert(table, unresolved, delivered, share, max_share))
    return sorted(alerts, key=lambda a: a.target_table)
