from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from pipelines.landing.files import SUCCESS_NAME, endpoint_prefix, list_keys, read_json


class NoCursorError(RuntimeError):
    pass


_RUN_DATE = re.compile(r"/dt=(\d{4}-\d{2}-\d{2})/")


def load_success_markers(
    write_target: str, landing_root: str, bucket: str, prefix: str, source: str, endpoint: str
) -> dict[str, list[dict[str, Any]]]:
    markers: dict[str, list[dict[str, Any]]] = {}
    for key in list_keys(write_target, landing_root, bucket, endpoint_prefix(prefix, source, endpoint)):
        if not key.endswith("/" + SUCCESS_NAME):
            continue
        match = _RUN_DATE.search(key)
        if not match:
            continue
        markers.setdefault(match.group(1), []).append(read_json(write_target, landing_root, bucket, key))
    return markers


def previous_run_date(
    markers_by_date: dict[str, list[dict[str, Any]]],
    run_date: str,
    slot_id: str | None = None,
    scope_keys: Any = None,
    exclude: tuple[str, str, str | None] | None = None,
) -> str | None:
    target_scope = set(scope_keys) if scope_keys else None

    def _is_excluded(day: str, marker: dict[str, Any]) -> bool:
        if exclude is None:
            return False
        ex_date, ex_mode, ex_slot = exclude
        m_mode = marker.get("mode")
        m_slot = marker.get("slot_id") or "manual"
        norm_ex_slot = ex_slot or "manual"
        return day == ex_date and m_mode == ex_mode and m_slot == norm_ex_slot

    def _matches(day: str, marker: dict[str, Any]) -> bool:
        if _is_excluded(day, marker):
            return False
        if not (day < run_date or (day == run_date and marker.get("mode") == "backfill")):
            return False
        if target_scope is not None:
            m_scope = marker.get("scope_keys")
            if m_scope:
                return bool(set(m_scope) & target_scope)
            return True
        return True

    candidates = [
        day for day, markers in markers_by_date.items()
        if any(_matches(day, marker) for marker in markers)
    ]
    return max(candidates) if candidates else None


def window_floor(previous_run: str, settle_window_days: int) -> str:
    return (date.fromisoformat(previous_run[:10]) - timedelta(days=int(settle_window_days))).isoformat()
