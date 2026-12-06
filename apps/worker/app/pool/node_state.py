from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
import datetime as dt
from typing import Any

STATE_RANK: dict[str, int] = {"computed": 0, "waiting": 1, "not_run": 2, "failed": 3}

MAX_ERROR_CHARS = 2000


@dataclass(frozen=True)
class NodeState:
    node_id: str
    state: str
    run_no: int
    batch_no: int | None = None
    waiting_on: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


def worse(a: NodeState, b: NodeState) -> NodeState:
    if a.run_no != b.run_no:
        return a if a.run_no > b.run_no else b
    return b if STATE_RANK[b.state] > STATE_RANK[a.state] else a


def merge_states(states: Iterable[NodeState]) -> dict[str, NodeState]:
    merged: dict[str, NodeState] = {}
    for s in states:
        merged[s.node_id] = worse(merged[s.node_id], s) if s.node_id in merged else s
    return merged


def waiting_on_for(fam: frozenset[str], fam_rt: dict[str, dt.date], d: dt.date, fields: Iterable[str]) -> dict[str, Any]:
    families = {f: (fam_rt[f].isoformat() if f in fam_rt else None) for f in sorted(fam) if f not in fam_rt or fam_rt[f] < d}
    return {"families": families, "fields": sorted(set(fields))}


def truncate_error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:MAX_ERROR_CHARS]


def attach_node_states(exc: BaseException, node_states: dict[str, NodeState]) -> None:
    exc.node_states = node_states


def node_states_of(exc: BaseException) -> dict[str, NodeState]:
    return getattr(exc, "node_states", {})
