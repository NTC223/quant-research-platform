from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timezone
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_MODE_ORDER: dict[str, int] = {
    "backfill": 0,
    "correction": 1,
    "incremental": 2,
}


@dataclass(frozen=True)
class Delivery:
    run_date: date
    slot_id: str
    mode: str
    scope_keys: tuple[str, ...]
    finished_at: datetime | None
    pulled_at: datetime | None
    window_floor: date | None
    path: str

    @classmethod
    def from_marker(cls, marker: dict[str, Any], path: str) -> Delivery:
        r_val = marker.get("run_date")
        if r_val is None:
            match = re.search(r"(?:dt=)?(?P<date>\d{4}-\d{2}-\d{2})", path)
            if match:
                r_date = date.fromisoformat(match.group("date"))
            else:
                raise ValueError(f"Không xác định được run_date từ marker hoặc path: {path}")
        elif isinstance(r_val, date):
            r_date = r_val
        else:
            r_date = date.fromisoformat(str(r_val))

        slot_id = str(marker.get("slot_id") or "manual")
        mode = str(marker.get("mode") or "")

        raw_scope = marker.get("scope_keys")
        if raw_scope is None:
            scope_keys: tuple[str, ...] = ()
        else:
            scope_keys = tuple(sorted(str(k) for k in raw_scope))

        fin_val = marker.get("finished_at")
        if not fin_val:
            finished_at = None
        elif isinstance(fin_val, datetime):
            finished_at = fin_val
        else:
            finished_at = datetime.fromisoformat(str(fin_val))

        pull_val = marker.get("pulled_at")
        if not pull_val:
            pulled_at = None
        elif isinstance(pull_val, datetime):
            pulled_at = pull_val
        else:
            pulled_at = datetime.fromisoformat(str(pull_val))

        wf_val = marker.get("window_floor")
        if not wf_val:
            window_floor = None
        elif isinstance(wf_val, datetime):
            window_floor = wf_val.date()
        elif isinstance(wf_val, date):
            window_floor = wf_val
        else:
            wf_str = str(wf_val)
            window_floor = date.fromisoformat(wf_str[:10])

        return cls(
            run_date=r_date,
            slot_id=slot_id,
            mode=mode,
            scope_keys=scope_keys,
            finished_at=finished_at,
            pulled_at=pulled_at,
            window_floor=window_floor,
            path=str(path),
        )


def _normalize_dt(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _mode_rank(mode: str) -> int:
    if mode in _MODE_ORDER:
        return _MODE_ORDER[mode]
    tokens = {part.strip() for part in mode.split("+") if part.strip()}
    if "backfill" in tokens:
        return 0
    if "correction" in tokens:
        return 1
    if "incremental" in tokens:
        return 2
    return 99


def delivery_order_key(d: Delivery) -> tuple:
    primary_ts = _normalize_dt(d.finished_at if d.finished_at is not None else d.pulled_at)
    pull_ts = _normalize_dt(d.pulled_at)
    return (
        primary_ts,
        pull_ts,
        _mode_rank(d.mode),
        d.slot_id,
        d.path,
    )


def group_units(deliveries: Iterable[Delivery]) -> dict[date, list[Delivery]]:
    units: dict[date, list[Delivery]] = {}
    for d in deliveries:
        units.setdefault(d.run_date, []).append(d)
    result: dict[date, list[Delivery]] = {}
    for r_date in sorted(units.keys()):
        unit = units[r_date]
        unit.sort(key=delivery_order_key)
        result[r_date] = unit
    return result


def fingerprint(unit: list[Delivery]) -> dict[str, str]:
    fp: dict[str, str] = {}
    for d in unit:
        key = f"{d.slot_id}|{d.mode}"
        val = d.finished_at.isoformat() if d.finished_at is not None else "null"
        fp[key] = val
    return dict(sorted(fp.items()))


def unit_scope_keys(unit: list[Delivery]) -> list[str]:
    if not unit:
        return []
    if any(not d.scope_keys for d in unit):
        return []
    combined: set[str] = set()
    for d in unit:
        combined.update(d.scope_keys)
    return sorted(combined)


def first_changed_date(
    landing: dict[date, list[Delivery]],
    logged: dict[date, dict[str, str]],
) -> date | None:
    for logged_date in sorted(logged.keys()):
        if logged_date not in landing:
            logger.warning(
                "Ngày %s có trong raw_load_log nhưng không còn trên landing; bỏ qua",
                logged_date,
            )

    changed_dates: list[date] = []
    for r_date, unit in landing.items():
        if r_date not in logged:
            changed_dates.append(r_date)
            continue
        fp_landing = fingerprint(unit)
        fp_logged = logged[r_date]
        if fp_landing != fp_logged:
            changed_dates.append(r_date)

    return min(changed_dates) if changed_dates else None


def parse_legacy_log_key(mode: str, slot_id: str | None) -> list[tuple[str, str]]:
    effective_slot = slot_id or "manual"
    tokens = [part.strip() for part in mode.split("+") if part.strip()]
    return [(effective_slot, tok) for tok in tokens]
