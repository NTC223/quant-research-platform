from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from pipelines.raw.scd2.units import Delivery

ACCEPT_ALL_MODES = frozenset({"backfill"})
_ORDERED_MODES = ["backfill", "incremental"]
_MODE_ORDER = {"backfill": 0, "incremental": 1}


class LandingModeError(ValueError):
    pass


def validate_landing_mode(mode: str) -> None:
    tokens = {part.strip() for part in mode.split("+") if part.strip()}
    if not tokens:
        raise LandingModeError("Landing mode không được để trống")
    invalid = tokens - {"backfill", "incremental"}
    if invalid:
        raise LandingModeError(
            f"Landing mode {mode!r} chứa token không hợp lệ {sorted(invalid)}; "
            f"chỉ chấp nhận 'backfill' hoặc 'incremental'"
        )


@dataclass(frozen=True)
class AppliedRun:
    run_date: date
    mode: str
    slot_id: str = "manual"
    scope_keys: tuple[str, ...] = ()


def combine_modes(modes: Iterable[str]) -> str:
    present = set()
    for m in modes:
        for part in m.split("+"):
            part = part.strip()
            if part:
                present.add(part)
    ordered = [m for m in _ORDERED_MODES if m in present]
    for m in sorted(present):
        if m not in _ORDERED_MODES:
            ordered.append(m)
    return "+".join(ordered)


def _order_key(run_date: date | str, mode: str | None = None) -> tuple[str, int]:
    return (str(run_date), _MODE_ORDER.get(mode or "", 9))


def order_runs(runs: Iterable[Any]) -> list[Any]:
    def _key(item: Any) -> tuple[str, int]:
        if isinstance(item, (tuple, list)):
            m = item[1] if len(item) > 1 and isinstance(item[1], str) else None
            return _order_key(item[0], m)
        return _order_key(item, None)
    return sorted(runs, key=_key)


def previous_run(
    applied: list[AppliedRun],
    run_date: date,
    scope_keys: Iterable[str] | None = None,
) -> date | None:
    target_scope = set(scope_keys) if scope_keys else None

    def _matches(run: AppliedRun) -> bool:
        if run.run_date >= run_date:
            return False
        if target_scope is not None:
            if run.scope_keys:
                return bool(set(run.scope_keys) & target_scope)
            return True
        return True

    earlier = [run.run_date for run in applied if _matches(run)]
    return max(earlier) if earlier else None


def acceptance_floor(
    applied: list[AppliedRun],
    run_date: date,
    mode: str,
    settle_window_days: int | None,
    scope_keys: Iterable[str] | None = None,
) -> date | None:
    if mode in ACCEPT_ALL_MODES or settle_window_days is None:
        return None
    previous = previous_run(applied, run_date, scope_keys=scope_keys)
    if previous is None:
        return None
    return previous - timedelta(days=int(settle_window_days))


def delivery_floor(
    d: Delivery,
    applied: list[AppliedRun],
    settle_window_days: int | None,
) -> date | None:
    if d.mode in ("backfill", "correction"):
        return None
    if d.window_floor is not None:
        return d.window_floor
    return acceptance_floor(
        applied,
        d.run_date,
        d.mode,
        settle_window_days,
        scope_keys=d.scope_keys,
    )

