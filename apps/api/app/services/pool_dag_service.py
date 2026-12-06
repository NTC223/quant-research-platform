from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import datetime as dt
import json
from typing import Any

from alpha_dsl import DAG, merge_dags
import asyncpg
import structlog

from app.db import pool_dag as repo

logger = structlog.get_logger()

MAX_LABEL_ARG = 24
MAX_GRAPH_ALPHAS = 4
MAX_FULL_GRAPH_NODES = 150
_CACHE_SIZE = 8
_ATTENTION = {"failed": 0, "waiting": 1, "pending": 2, "done": 3}


@dataclass(frozen=True)
class NightDag:
    alpha_ids: tuple[int, ...]
    names: dict[int, str]
    by_id: dict[str, dict[str, Any]]
    labels: dict[str, str]
    visible: list[str]
    outputs: dict[int, str]
    alpha_nodes: dict[int, set[str]]
    users: dict[str, list[int]]
    consumers: dict[str, list[str]] = field(default_factory=dict)
    unmerged_nodes: int = 0
    order: dict[str, int] = field(default_factory=dict)


_cache: OrderedDict[tuple[dt.date, tuple[int, ...]], NightDag] = OrderedDict()


def clear_cache() -> None:
    _cache.clear()


def _is_visible(node: dict[str, Any]) -> bool:
    return node.get("kind") != "literal"


def node_label(node: dict[str, Any], by_id: dict[str, dict[str, Any]], output_of: int | None = None,
               labels: dict[str, str] | None = None) -> str:
    if output_of is not None:
        return f"output #{output_of}"
    if labels is not None and node["id"] in labels:
        return labels[node["id"]]
    kind = node.get("kind")
    if kind == "field":
        label = str(node.get("ref"))
    elif kind == "literal":
        label = str(node.get("value"))
    else:
        children = [by_id[c] for c in node.get("children", []) if by_id[c].get("value_type") != "CONFIG"]
        placeholders = iter("x") if sum(_is_visible(c) for c in children) == 1 else iter("abcdefghijklmnopqrstuvwyz")
        args = []
        for child in children:
            text = node_label(child, by_id, labels=labels)
            args.append(text if len(text) <= MAX_LABEL_ARG or not _is_visible(child) else next(placeholders))
        ref = node.get("ref")
        if kind == "binary":
            label = f"{args[0]} {ref} {args[1]}"
        elif kind == "unary":
            label = f"{ref}{args[0]}"
        elif kind == "ternary":
            label = f"{args[0]} ? {args[1]} : {args[2]}"
        else:
            label = f"{ref}({', '.join(args)})"
    if labels is not None:
        labels[node["id"]] = label
    return label


def _artifact_of(code: Any) -> dict[str, Any] | None:
    if isinstance(code, str):
        try:
            code = json.loads(code)
        except ValueError:
            return None
    artifact = code.get("artifact") if isinstance(code, dict) else None
    return artifact if isinstance(artifact, dict) and artifact.get("dag") else None


def build_night_dag(alpha_ids: list[int], rows: list[Any]) -> NightDag:
    dags: dict[str, DAG] = {}
    outputs: dict[int, str] = {}
    names: dict[int, str] = {}
    for row in rows:
        aid = int(row["id"])
        names[aid] = row["name"]
        artifact = _artifact_of(row["code"])
        if artifact is None:
            logger.warning("pool_dag.alpha_without_artifact", alpha_id=aid)
            continue
        raw_outputs = artifact["dag"].get("outputs") or {}
        final = next((v for k, v in raw_outputs.items() if k.endswith(".final")), None) or next(iter(raw_outputs.values()), None)
        if final is None:
            logger.warning("pool_dag.alpha_without_output", alpha_id=aid)
            continue
        dags[str(aid)] = DAG.from_dict({**artifact["dag"], "outputs": {f"{aid}.final": final}})
        outputs[aid] = final

    merged = merge_dags(dags).to_dict() if dags else {"nodes": [], "outputs": {}}
    by_id = {n["id"]: n for n in merged["nodes"]}
    visible = [n["id"] for n in merged["nodes"] if _is_visible(n)]
    order = {nid: i for i, nid in enumerate(visible)}
    labels: dict[str, str] = {}
    for nid in [n["id"] for n in merged["nodes"]]:
        node_label(by_id[nid], by_id, labels=labels)

    alpha_nodes: dict[int, set[str]] = {}
    users: dict[str, list[int]] = {nid: [] for nid in visible}
    for key, dag in dags.items():
        aid = int(key)
        alpha_nodes[aid] = {n.id for n in dag.nodes if _is_visible(by_id[n.id])}
        for nid in alpha_nodes[aid]:
            users[nid].append(aid)

    consumers: dict[str, list[str]] = {nid: [] for nid in visible}
    for nid in visible:
        for child in by_id[nid].get("children", []):
            if child in consumers:
                consumers[child].append(nid)

    return NightDag(
        alpha_ids=tuple(alpha_ids),
        names=names,
        by_id=by_id,
        labels=labels,
        visible=visible,
        outputs=outputs,
        alpha_nodes=alpha_nodes,
        users=users,
        consumers=consumers,
        unmerged_nodes=sum(len(s) for s in alpha_nodes.values()),
        order=order,
    )


async def load_night_dag(conn: asyncpg.Connection, session_d: dt.date, alpha_ids: list[int]) -> NightDag:
    key = (session_d, tuple(alpha_ids))
    cached = _cache.get(key)
    if cached is not None:
        _cache.move_to_end(key)
        return cached
    night_dag = build_night_dag(alpha_ids, await repo.load_alpha_rows(conn, alpha_ids))
    _cache[key] = night_dag
    while len(_cache) > _CACHE_SIZE:
        _cache.popitem(last=False)
    return night_dag


def _state(states: dict[str, dict[str, Any]], nid: str) -> str:
    row = states.get(nid)
    return row["state"] if row else "pending"


def alpha_status(night_dag: NightDag, states: dict[str, dict[str, Any]], aid: int) -> str:
    nodes = night_dag.alpha_nodes.get(aid)
    if not nodes:
        return "pending"
    found = {_state(states, nid) for nid in nodes}
    if "failed" in found:
        return "failed"
    if "waiting" in found:
        return "waiting"
    return "pending" if found & {"not_run", "pending"} else "done"


def _alpha_note(night_dag: NightDag, states: dict[str, dict[str, Any]], aid: int, status: str) -> str:
    if aid not in night_dag.alpha_nodes:
        return "no artifact"
    nodes = night_dag.alpha_nodes[aid]
    if status == "failed":
        first = min((n for n in nodes if _state(states, n) == "failed"), key=night_dag.order.get)
        return f"failed at {night_dag.labels[first]}"
    if status == "waiting":
        families = sorted({f for n in nodes if _state(states, n) == "waiting"
                           for f in (states[n]["waiting_on"] or {}).get("families", {})})
        return f"waiting for {', '.join(families)}" if families else "waiting for data"
    if status == "pending":
        return "not run" if any(_state(states, n) == "not_run" for n in nodes) else "pending"
    return ""


def alpha_item(night_dag: NightDag, states: dict[str, dict[str, Any]], aid: int, status: str | None = None) -> dict[str, Any]:
    if status is None:
        status = alpha_status(night_dag, states, aid)
    return {
        "alpha_id": aid,
        "name": night_dag.names.get(aid, f"#{aid}"),
        "status": status,
        "node_count": len(night_dag.alpha_nodes.get(aid, ())),
        "note": _alpha_note(night_dag, states, aid, status),
    }


def list_alphas(night_dag: NightDag, states: dict[str, dict[str, Any]], *, q: str | None, status: str | None,
                offset: int, limit: int) -> dict[str, Any]:
    alphas = [(aid, alpha_status(night_dag, states, aid)) for aid in night_dag.alpha_ids]
    if q:
        needle = q.strip().lower()
        alphas = [
            (aid, st) for aid, st in alphas
            if needle in night_dag.names.get(aid, f"#{aid}").lower() or needle in str(aid)
        ]
    if status:
        alphas = [(aid, st) for aid, st in alphas if st == status]
    alphas.sort(key=lambda t: (_ATTENTION[t[1]], t[0]))
    total = len(alphas)
    items = [alpha_item(night_dag, states, aid, st) for aid, st in alphas[offset:offset + limit]]
    return {"items": items, "total": total}


def _graph_node(night_dag: NightDag, states: dict[str, dict[str, Any]], nid: str, drawn: Any) -> dict[str, Any]:
    node = night_dag.by_id[nid]
    output_of = next((a for a in drawn if night_dag.outputs.get(a) == nid), None)
    kind = "output" if output_of is not None else ("field" if node.get("kind") == "field" else "operator")
    return {
        "id": nid,
        "label": node_label(node, night_dag.by_id, output_of=output_of, labels=night_dag.labels),
        "kind": kind,
        "state": _state(states, nid),
        "shared_count": len(night_dag.users.get(nid, ())),
        "output_of": output_of,
    }


def build_graph(night_dag: NightDag, states: dict[str, dict[str, Any]], alpha_ids: Any) -> dict[str, Any]:
    wanted = set().union(*(night_dag.alpha_nodes.get(a, set()) for a in alpha_ids)) if alpha_ids else set()
    nodes = [_graph_node(night_dag, states, nid, alpha_ids) for nid in night_dag.visible if nid in wanted]
    edges = [
        (child, nid)
        for nid in night_dag.visible if nid in wanted
        for child in night_dag.by_id[nid].get("children", []) if child in wanted
    ]
    return {"nodes": nodes, "edges": edges}


def _stopped_batches(night_dag: NightDag, states: dict[str, dict[str, Any]], batches: list[Any],
                     latest_run: int | None) -> list[dict[str, Any]]:
    if latest_run is None:
        return []
    rows = [(nid, r) for nid, r in states.items() if r["run_no"] == latest_run]

    def stopped(batch_no: int | None, error: str | None) -> dict[str, Any]:
        same = [(nid, r) for nid, r in rows if r["batch_no"] == batch_no]
        failed = next((nid for nid, r in same if r["state"] == "failed"), None)
        not_run = [r for _, r in same if r["state"] == "not_run"]
        if error is None:
            error = next((r["error"] for _, r in same if r["state"] in ("failed", "not_run") and r["error"]), None)
        return {
            "run_no": latest_run,
            "batch_no": batch_no,
            "failed_node_id": failed,
            "failed_node_label": _label_for(night_dag, failed),
            "not_run_count": len(not_run),
            "error": error,
        }

    result = [stopped(b["batch_no"], b["error"]) for b in batches if b["run_no"] == latest_run and b["state"] == "failed"]
    if any(r["batch_no"] is None and r["state"] in ("failed", "not_run") for _, r in rows):
        result.insert(0, stopped(None, None))
    return result


def _label_for(night_dag: NightDag, nid: str | None) -> str | None:
    if nid is None or nid not in night_dag.by_id:
        return None
    output_of = next((a for a in night_dag.alpha_ids if night_dag.outputs.get(a) == nid), None)
    return node_label(night_dag.by_id[nid], night_dag.by_id, output_of=output_of, labels=night_dag.labels)


def _latest_run(states: dict[str, dict[str, Any]], batches: list[Any]) -> int | None:
    runs = [r["run_no"] for r in states.values()] + [b["run_no"] for b in batches]
    return max(runs) if runs else None


def _skipped_alphas(raw: Any) -> dict[str, float]:
    data = json.loads(raw) if isinstance(raw, str) else raw
    return {str(k): float(v) for k, v in (data or {}).items()}


def build_summary(night: Any, night_dag: NightDag, states: dict[str, dict[str, Any]], batches: list[Any]) -> dict[str, Any]:
    latest_run = _latest_run(states, batches)
    node_counts = {"computed": 0, "waiting": 0, "failed": 0, "not_run": 0, "pending": 0}
    for nid in night_dag.visible:
        node_counts[_state(states, nid)] += 1

    waiting_families: dict[str, dt.date | None] = {}
    for nid in night_dag.visible:
        row = states.get(nid)
        if not row or row["state"] != "waiting":
            continue
        for family, ready in (row["waiting_on"] or {}).get("families", {}).items():
            ready_d = dt.date.fromisoformat(ready) if ready else None
            if family not in waiting_families:
                waiting_families[family] = ready_d
            elif waiting_families[family] is not None:
                waiting_families[family] = None if ready_d is None else min(waiting_families[family], ready_d)

    alpha_counts = {"failed": 0, "waiting": 0, "pending": 0, "done": 0}
    for aid in night_dag.alpha_ids:
        alpha_counts[alpha_status(night_dag, states, aid)] += 1

    in_run = [b for b in batches if b["run_no"] == latest_run]
    merged = len(night_dag.visible)
    unmerged = night_dag.unmerged_nodes
    updates = [r["updated_at"] for r in states.values() if r["updated_at"]]
    return {
        "session_d": night["session_d"],
        "state": night["state"],
        "held": night["held"],
        "held_reason": night["held_reason"],
        "partial_runs": night["partial_runs"],
        "skipped_alphas": _skipped_alphas(night["skipped_alphas"]),
        "current_run_no": latest_run,
        "batches_done": sum(b["state"] == "done" for b in in_run),
        "batches_total": len(in_run),
        "node_counts": node_counts,
        "waiting_families": waiting_families,
        "alpha_counts": alpha_counts,
        "stopped_batches": _stopped_batches(night_dag, states, batches, latest_run),
        "merged_nodes": merged,
        "unmerged_nodes": unmerged,
        "saving_ratio": 1 - merged / unmerged if unmerged else 0.0,
        "updated_at": max(updates) if updates else night["updated_at"],
    }


def build_node_detail(night_dag: NightDag, states: dict[str, dict[str, Any]], batches: list[Any], nid: str, *,
                      offset: int, limit: int) -> dict[str, Any] | None:
    if nid not in night_dag.users:
        return None
    node = night_dag.by_id[nid]
    row = states.get(nid)
    state = _state(states, nid)
    stopped_by = None
    if state == "not_run":
        stopped_by = next(
            (s for s in _stopped_batches(night_dag, states, batches, row["run_no"]) if s["batch_no"] == row["batch_no"]),
            None,
        )
    users = night_dag.users[nid]
    output_of = next((a for a in night_dag.alpha_ids if night_dag.outputs.get(a) == nid), None)
    kind = "output" if output_of is not None else ("field" if node.get("kind") == "field" else "operator")
    return {
        "id": nid,
        "label": _label_for(night_dag, nid),
        "kind": kind,
        "state": state,
        "waiting_on": (row["waiting_on"] or {}) if row else {},
        "error": row["error"] if row else None,
        "run_no": row["run_no"] if row else None,
        "batch_no": row["batch_no"] if row else None,
        "stopped_by": stopped_by,
        "parent_ids": [c for c in node.get("children", []) if c in night_dag.users],
        "child_ids": night_dag.consumers.get(nid, []),
        "shared_count": len(users),
        "alphas": [alpha_item(night_dag, states, a) for a in users[offset:offset + limit]],
        "alphas_total": len(users),
    }
