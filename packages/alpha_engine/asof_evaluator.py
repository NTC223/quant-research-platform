from __future__ import annotations

import time
from collections.abc import Collection, Mapping
from typing import Any

import numpy as np
import polars as pl

from .basis import BASIS_PRICE_COL, BASIS_SPLIT_COL, to_hat, to_seen
from .entity import ENTITY_KEY
from .errors import EvaluationError, NodeEvaluationError, ResourceBudgetError
from .polars_evaluator import _canonical, constant_outputs, dag_parts, evaluate_dag, node_expr
from .polars_ops import UNIVERSE_MASK_COLUMN

_STATEFUL_RULE = "stateful"
_TS_RULE_PREFIX = "ts_"


def _entry(basis: dict[str, dict[str, Any]], node_id: Any) -> dict[str, Any]:
    entry = basis.get(node_id)
    if not isinstance(entry, dict) or entry.get("cls") not in ("INV", "HOM", "GEN"):
        raise EvaluationError(f"Node '{node_id}' thiếu chú thích nền; biên dịch lại")
    return entry


def _seen(node: dict[str, Any], entry: dict[str, Any]) -> pl.Expr:
    if node.get("kind") == "field":
        return _canonical(pl.col(node["ref"]))
    return _canonical(to_seen(pl.col(node["id"]), entry["p"], entry["q"]))


def _seen_children(node: dict[str, Any], cache: dict[str, Any], basis: dict[str, dict[str, Any]],
                   by_id: dict[Any, dict[str, Any]]) -> dict[str, Any]:
    view: dict[str, Any] = {}
    for child_id in node.get("children", []):
        if child_id not in cache:
            continue
        value = cache[child_id]
        entry = _entry(basis, child_id)
        if isinstance(value, pl.Expr) and entry["cls"] == "HOM":
            value = _seen(by_id[child_id], entry)
        view[child_id] = value
    return view


def _has_own_window(node: dict[str, Any], entry: dict[str, Any], basis: dict[str, dict[str, Any]]) -> bool:
    own = entry.get("lb") or 0
    child = max(((basis.get(c) or {}).get("lb") or 0 for c in node.get("children", [])), default=0)
    return own > child


def _grid_shape(frame: pl.DataFrame) -> tuple[int, int]:
    n = frame[ENTITY_KEY].n_unique()
    days = frame["date"].n_unique()
    ok = n > 0 and days > 0 and frame.height == n * days
    if ok:
        pos = pl.int_range(pl.len())
        ok = bool(frame.select((
            (pl.col("date") == pl.col("date").gather(pos % days)).all()
            & (pl.col(ENTITY_KEY) == pl.col(ENTITY_KEY).gather(pos - pos % days)).all()
            & (pl.col("date").head(days).diff().drop_nulls() > 0).all()
            & (pl.col(ENTITY_KEY).gather_every(days).n_unique() == n)
            & pl.col("date").is_not_null().all() & pl.col(ENTITY_KEY).is_not_null().all()).alias("ok")).item())
    if not ok:
        raise EvaluationError(
            f"Đường xếp chồng cần khung là lưới đủ sắp theo [{ENTITY_KEY}, date]: {frame.height} dòng, {n} chứng khoán, "
            f"{days} ngày không thoả")
    return n, days


def _stack_block(root: dict[str, Any], by_id: dict[Any, dict[str, Any]], basis: dict[str, dict[str, Any]],
                 cache: dict[str, Any]) -> tuple[set[Any], list[Any], set[Any]]:
    members: set[Any] = set()
    leaves: list[Any] = []
    constants: set[Any] = set()
    todo = [root["id"]]
    while todo:
        node_id = todo.pop()
        if node_id in members:
            continue
        members.add(node_id)
        for child_id in by_id[node_id].get("children", []):
            if child_id not in cache:
                raise EvaluationError(f"Child node '{child_id}' was not evaluated before parent '{node_id}'")
            if _entry(basis, child_id)["cls"] == "GEN":
                todo.append(child_id)
            elif isinstance(cache[child_id], pl.Expr):
                if child_id not in leaves:
                    leaves.append(child_id)
            else:
                sub = [child_id]
                while sub:
                    const_id = sub.pop()
                    if const_id not in constants:
                        constants.add(const_id)
                        sub.extend(by_id[const_id].get("children", []))
    return members, leaves, constants


def _stack_index(taus: np.ndarray, depth: int, n: int, days: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    shape = (len(taus), n, depth)
    tau = np.broadcast_to(taus[:, None, None], shape)
    ent = np.broadcast_to(np.arange(n, dtype=np.int64)[None, :, None], shape)
    di = tau - (depth - 1) + np.arange(depth, dtype=np.int64)[None, None, :]
    return (ent * days + di).reshape(-1), tau.reshape(-1), di.reshape(-1), ent.reshape(-1)


_LAST, _ROW, _G_TAU, _GS_TAU, _G_ROW, _GS_ROW = "__last", "__row", "__g_tau", "__gs_tau", "__g_row", "__gs_row"
_INTERNAL_COLUMNS = frozenset((_LAST, _ROW, _G_TAU, _GS_TAU, _G_ROW, _GS_ROW))


def _stacked_node(node: dict[str, Any], entry: dict[str, Any], frame: pl.DataFrame, by_id: dict[Any, dict[str, Any]],
                  basis: dict[str, dict[str, Any]], cache: dict[str, Any], max_stack_rows: int,
                  stack_chunk_rows: int, tail_days: int | None = None) -> pl.Series:
    node_id = node.get("id")
    members, leaves, constants = _stack_block(node, by_id, basis, cache)
    ts_nodes = 0
    for member_id in members:
        member_entry = _entry(basis, member_id)
        rule = member_entry.get("rule")
        if isinstance(rule, str) and rule.startswith(_TS_RULE_PREFIX):
            ts_nodes += 1
            if not _has_own_window(by_id[member_id], member_entry, basis):
                raise EvaluationError(
                    f"Operator '{by_id[member_id].get('ref')}' (node '{member_id}') trên vế phụ thuộc nền cần cửa sổ là "
                    f"một hằng số viết trực tiếp và lớn hơn 0; chú thích nền không ghi được cửa sổ của nó")
    window = int(entry.get("lb") or 0) + ts_nodes
    n, days = _grid_shape(frame)
    rows_per_day = n * (window + 1)
    if rows_per_day > max_stack_rows:
        raise ResourceBudgetError(
            f"Node '{node_id}' ({node.get('ref')}): đường xếp chồng cần {rows_per_day} dòng cho một ngày nền "
            f"(L = {window}, n = {n}), vượt trần {max_stack_rows} dòng")
    chunk = max(1, min(max_stack_rows, stack_chunk_rows) // rows_per_day)

    source: list[pl.Expr] = []
    scaled: list[pl.Expr] = []
    drop_after: list[str] = [_G_TAU, _GS_TAU]
    need_row_factors = False
    for leaf_id in leaves:
        leaf_entry = _entry(basis, leaf_id)
        leaf = by_id[leaf_id]
        if leaf_entry["cls"] != "HOM":
            if leaf.get("kind") == "field":
                source.append(pl.col(leaf["ref"]).alias(leaf_id))
            else:
                source.append(pl.col(leaf_id))
            continue
        p, q = leaf_entry["p"], leaf_entry["q"]
        if leaf.get("kind") == "field":
            source.append(pl.col(leaf["ref"]).alias(leaf_id))
            need_row_factors = True
            rescaled = _canonical(pl.col(leaf_id) * (pl.col(_G_ROW) / pl.col(_G_TAU)) ** p
                                  * (pl.col(_GS_ROW) / pl.col(_GS_TAU)) ** q)
            seen_from_tau = rescaled
        else:
            source.append(pl.col(leaf_id))
            seen_from_tau = _canonical(pl.col(leaf_id) * pl.col(_G_TAU) ** (-p) * pl.col(_GS_TAU) ** (-q))
        scaled.append(seen_from_tau.alias(leaf_id))
    if need_row_factors:
        source += [pl.col(BASIS_PRICE_COL).alias(_G_ROW), pl.col(BASIS_SPLIT_COL).alias(_GS_ROW)]
        drop_after += [_G_ROW, _GS_ROW]
    if UNIVERSE_MASK_COLUMN in frame.columns:
        source.append(pl.col(UNIVERSE_MASK_COLUMN))
    source_frame = frame.select(source)
    g_all, gs_all = frame[BASIS_PRICE_COL], frame[BASIS_SPLIT_COL]

    keep = members | set(leaves) | constants
    sub_dag = {"nodes": [n_ for n_ in by_id.values() if n_.get("id") in keep], "outputs": {"__stack": node_id}}

    warm = min(window, days)
    if tail_days is None:
        start_tau = 0
    else:
        start_tau = max(0, days - max(1, tail_days))

    plan = []
    if start_tau < warm:
        plan += [(np.arange(t, t + 1, dtype=np.int64), t + 1) for t in range(start_tau, warm)]
        chunk_start = warm
    else:
        chunk_start = start_tau

    plan += [(np.arange(t, min(t + chunk, days), dtype=np.int64), window + 1)
             for t in range(chunk_start, days, chunk)]

    parts: list[pl.DataFrame] = []
    for taus, depth in plan:
        rows, tau, di, ent = _stack_index(taus, depth, n, days)
        base_rows = pl.Series(ent * days + tau)
        stacked = source_frame.select(pl.all().gather(pl.Series(rows))).with_columns(
            g_all.gather(base_rows).alias(_G_TAU), gs_all.gather(base_rows).alias(_GS_TAU),
            pl.Series(_LAST, di == tau), base_rows.alias(_ROW),
            pl.Series(ENTITY_KEY, tau * n + ent), pl.Series("date", tau * days + di))
        if scaled:
            stacked = stacked.with_columns(scaled)
        result = evaluate_dag(sub_dag, stacked.drop(drop_after), precomputed=leaves)
        parts.append(result.filter(pl.col(_LAST)).select(_ROW, pl.col(node_id)))

    if start_tau > 0:
        missing_rows = (np.arange(n, dtype=np.int64)[:, None] * days + np.arange(start_tau, dtype=np.int64)[None, :]).reshape(-1)
        dtype = parts[0][node_id].dtype if parts else pl.Float64
        missing_df = pl.DataFrame([
            pl.Series(_ROW, missing_rows, dtype=pl.Int64),
            pl.repeat(None, len(missing_rows), dtype=dtype, eager=True).alias(node_id),
        ])
        parts.append(missing_df)

    out = pl.concat(parts).sort(_ROW)
    if out.height != frame.height:
        raise EvaluationError(f"Node '{node_id}': đường xếp chồng trả {out.height} dòng, khung có {frame.height}")
    return out[node_id]


def node_classes(dag: dict[str, Any], basis: dict[str, dict[str, Any]]) -> dict[str, str]:
    return {str(node["id"]): _entry(basis, node["id"])["cls"] for node in dag.get("nodes", [])}


def cut_safe(dag: dict[str, Any], basis: dict[str, dict[str, Any]]) -> set[str]:
    nodes = dag.get("nodes", [])
    by_id: dict[Any, dict[str, Any]] = {n["id"]: n for n in nodes}

    stacked_inner_gens: set[str] = set()
    for node in nodes:
        nid = node["id"]
        entry = _entry(basis, nid)
        rule = entry.get("rule")
        if (
            entry["cls"] == "GEN"
            and rule != _STATEFUL_RULE
            and isinstance(rule, str)
            and rule.startswith(_TS_RULE_PREFIX)
        ):
            todo = list(node.get("children", []))
            visited: set[str] = set()
            while todo:
                cid = todo.pop()
                if cid in visited:
                    continue
                visited.add(cid)
                if cid not in by_id:
                    continue
                c_entry = _entry(basis, cid)
                if c_entry["cls"] == "GEN":
                    stacked_inner_gens.add(str(cid))
                    todo.extend(by_id[cid].get("children", []))

    scalar_constants: set[str] = set()
    for node in nodes:
        nid = str(node["id"])
        kind = node.get("kind")
        matrix = node.get("value_type") == "NUMERIC_MATRIX"
        if kind == "literal":
            if not matrix:
                scalar_constants.add(nid)
        elif kind in ("binary", "unary", "call", "ternary"):
            children = [str(c) for c in node.get("children", [])]
            if children and all(c in scalar_constants for c in children) and not matrix:
                scalar_constants.add(nid)

    safe: set[str] = set()
    for node in nodes:
        nid = str(node["id"])
        kind = node.get("kind")
        if kind == "field":
            continue
        if nid in scalar_constants:
            continue
        cls = _entry(basis, nid)["cls"]
        if cls in ("INV", "HOM"):
            safe.add(nid)
        elif cls == "GEN":
            if nid not in stacked_inner_gens:
                safe.add(nid)

    return safe


def prune_dag(dag: dict[str, Any], targets: Collection[str],
              precomputed: Collection[str] = ()) -> dict[str, Any]:
    nodes, outputs = dag_parts(dag)
    by_id = {n["id"]: n for n in nodes if "id" in n}
    precomputed_set = set(precomputed) if precomputed else set()
    targets_set = set(targets) if targets else set()

    needed: set[str] = set()
    stack = [t for t in targets_set if t in by_id]

    while stack:
        nid = stack.pop()
        if nid in needed:
            continue
        needed.add(nid)
        if nid in precomputed_set:
            continue
        node = by_id.get(nid)
        if node:
            for child_id in node.get("children", []):
                if child_id in by_id and child_id not in needed:
                    stack.append(child_id)

    pruned_nodes = [n for n in nodes if n.get("id") in needed]
    pruned_outputs = {k: v for k, v in outputs.items() if v in needed}

    return {
        **dag,
        "nodes": pruned_nodes,
        "outputs": pruned_outputs,
    }


def _block_members_and_leaves(root: dict[str, Any], by_id: dict[Any, dict[str, Any]],
                              basis: dict[str, dict[str, Any]]) -> tuple[set[Any], set[Any]]:
    members: set[Any] = set()
    leaves: set[Any] = set()
    todo = [root["id"]]
    while todo:
        node_id = todo.pop()
        if node_id in members:
            continue
        members.add(node_id)
        for child_id in by_id.get(node_id, {}).get("children", []):
            if child_id not in by_id:
                continue
            child_entry = _entry(basis, child_id)
            if child_entry["cls"] == "GEN":
                todo.append(child_id)
            else:
                leaves.add(child_id)
    return members, leaves


def release_schedule(dag: dict[str, Any], basis: dict[str, dict[str, Any]],
                     keep: Collection[str] = ()) -> dict[str, list[str]]:
    nodes, outputs = dag_parts(dag)
    by_id = {n["id"]: n for n in nodes if "id" in n}
    node_order = {n["id"]: idx for idx, n in enumerate(nodes)}
    keep_set = set(keep) if keep else set()
    output_set = set(outputs.values())

    scalar_constants: set[str] = set()
    for node in nodes:
        nid = str(node["id"])
        kind = node.get("kind")
        matrix = node.get("value_type") == "NUMERIC_MATRIX"
        if kind == "literal":
            if not matrix:
                scalar_constants.add(nid)
        elif kind in ("binary", "unary", "call", "ternary"):
            children = [str(c) for c in node.get("children", [])]
            if children and all(c in scalar_constants for c in children) and not matrix:
                scalar_constants.add(nid)

    protected = {
        n["id"]
        for n in nodes
        if (n.get("kind") == "literal" and not (n.get("value_type") == "NUMERIC_MATRIX"))
        or n["id"] in keep_set
        or str(n["id"]) in keep_set
        or n["id"] in output_set
        or str(n["id"]) in output_set
        or str(n["id"]) in scalar_constants
    }

    candidates = [n["id"] for n in nodes if n["id"] not in protected]
    users: dict[Any, set[Any]] = {c: set() for c in candidates}

    for p in nodes:
        pid = p["id"]
        for cid in p.get("children", []):
            if cid in users:
                users[cid].add(pid)

    for s in nodes:
        sid = s["id"]
        entry = _entry(basis, sid)
        rule = entry.get("rule")
        if (
            entry.get("cls") == "GEN"
            and rule != _STATEFUL_RULE
            and isinstance(rule, str)
            and rule.startswith(_TS_RULE_PREFIX)
        ):
            members, leaves = _block_members_and_leaves(s, by_id, basis)
            for c in members:
                if c in users:
                    users[c].add(sid)
            for c in leaves:
                if c in users and by_id[c].get("kind") != "field":
                    users[c].add(sid)

    sched: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    for c in candidates:
        c_users = users[c]
        if not c_users:
            sched[c].append(c)
        else:
            last_user = max(c_users, key=lambda u: node_order.get(u, -1))
            sched[last_user].append(c)

    for nid in sched:
        sched[nid].sort(key=lambda c: node_order.get(c, 0))

    return sched


def live_peak(dag: dict[str, Any], basis: dict[str, dict[str, Any]],
              keep: Collection[str] = (), precomputed: Collection[str] = ()) -> int:
    sched = release_schedule(dag, basis, keep=keep)
    nodes, outputs = dag_parts(dag)
    precomputed_set = set(precomputed) if precomputed else set()
    output_set = set(outputs.values())
    keep_set = set(keep) if keep else set()

    scalar_constants: set[str] = set()
    for node in nodes:
        nid = str(node["id"])
        kind = node.get("kind")
        matrix = node.get("value_type") == "NUMERIC_MATRIX"
        if kind == "literal":
            if not matrix:
                scalar_constants.add(nid)
        elif kind in ("binary", "unary", "call", "ternary"):
            children = [str(c) for c in node.get("children", [])]
            if children and all(c in scalar_constants for c in children) and not matrix:
                scalar_constants.add(nid)

    current_live: set[str] = set()
    peak = 0

    for node in nodes:
        node_id = node.get("id")
        is_node_col = False
        if node_id in precomputed_set or str(node_id) in precomputed_set:
            is_node_col = True
        else:
            kind = node.get("kind")
            if kind == "literal":
                if node.get("value_type") == "NUMERIC_MATRIX":
                    is_node_col = True
            elif kind == "field":
                if node_id in output_set or str(node_id) in output_set or node_id in keep_set or str(node_id) in keep_set:
                    is_node_col = True
            elif str(node_id) not in scalar_constants:
                is_node_col = True

        if is_node_col:
            current_live.add(node_id)

        peak = max(peak, len(current_live))

        for drop_id in sched.get(node_id, []):
            current_live.discard(drop_id)

    return peak


_SPECIAL_UNBOUNDED_OPS = frozenset({"ts_backfill", "trade_when", "days_from_last_change"})


def tail_rows_needed(dag: dict[str, Any], basis: dict[str, dict[str, Any]],
                     output_tail: Mapping[str, int], total_rows: int) -> dict[str, int]:
    nodes, outputs = dag_parts(dag)
    by_id = {n["id"]: n for n in nodes if "id" in n}

    needed: dict[str, int] = {}
    for k_out, tail in output_tail.items():
        nid = k_out
        if nid not in by_id and nid in outputs and outputs[nid] in by_id:
            nid = outputs[nid]
        if nid in by_id:
            needed[nid] = max(needed.get(nid, 0), int(tail))

    for node in reversed(nodes):
        nid = node.get("id")
        if nid not in needed:
            continue
        k_parent = needed[nid]
        entry = basis.get(nid, {})
        rule = entry.get("rule")
        ref = node.get("ref") or ""

        if rule == _STATEFUL_RULE or ref in _SPECIAL_UNBOUNDED_OPS:
            child_req = total_rows
        elif (ref and ref.startswith("ts_")) or (isinstance(rule, str) and rule.startswith(_TS_RULE_PREFIX)):
            if _has_own_window(node, entry, basis):
                own = entry.get("lb") or 0
                child_max = max(((basis.get(c) or {}).get("lb") or 0 for c in node.get("children", [])), default=0)
                window = own - child_max
                child_req = k_parent + window
            else:
                child_req = total_rows
        else:
            child_req = k_parent

        for cid in node.get("children", []):
            needed[cid] = max(needed.get(cid, 0), child_req)

    return {nid: min(total_rows, max(1, val)) for nid, val in needed.items()}


def evaluate_dag_asof(dag: dict[str, Any], frame: pl.DataFrame, basis: dict[str, dict[str, Any]], *,
                      release: bool = False,
                      stack_tail: Mapping[str, int] | None = None,
                      max_stack_rows: int = 20_000_000, stack_chunk_rows: int = 3_000_000
                      ) -> pl.DataFrame:
    df, _ = evaluate_dag_asof_partial(
        dag,
        frame,
        basis,
        release=release,
        stack_tail=stack_tail,
        max_stack_rows=max_stack_rows,
        stack_chunk_rows=stack_chunk_rows,
    )
    return df


_DIAGNOSE_DEADLINE_S = 300.0


def _op_of(node: dict[str, Any]) -> str | None:
    return node.get("ref") or node.get("kind")


def _find_failing_node(steps: list[tuple[str, pl.LazyFrame]], cause: Exception) -> str | None:
    if not steps or isinstance(cause, MemoryError):
        return None
    deadline = time.monotonic() + _DIAGNOSE_DEADLINE_S

    def fails(index: int) -> bool:
        try:
            steps[index][1].collect()
        except type(cause):
            return True
        return False

    try:
        if time.monotonic() >= deadline or not fails(len(steps) - 1):
            return None
        low, high = 0, len(steps) - 1
        while low < high:
            if time.monotonic() >= deadline:
                return None
            mid = (low + high) // 2
            if fails(mid):
                high = mid
            else:
                low = mid + 1
    except Exception:
        return None
    return steps[low][0]


def _located(steps: list[tuple[str, pl.LazyFrame]], by_id: Mapping[Any, dict[str, Any]],
             cause: Exception) -> NodeEvaluationError:
    node_id = _find_failing_node(steps, cause)
    return NodeEvaluationError(node_id, _op_of(by_id[node_id]) if node_id is not None else None, cause)


def evaluate_dag_asof_partial(dag: dict[str, Any], frame: pl.DataFrame, basis: dict[str, dict[str, Any]], *,
                              precomputed: Mapping[str, pl.Series] | None = None, keep: Collection[str] = (),
                              release: bool = False,
                              locate_failure: bool = False,
                              stack_tail: Mapping[str, int] | None = None,
                              max_stack_rows: int = 20_000_000, stack_chunk_rows: int = 3_000_000
                              ) -> tuple[pl.DataFrame, dict[str, pl.Series]]:
    nodes, outputs = dag_parts(dag)
    missing = [c for c in (BASIS_PRICE_COL, BASIS_SPLIT_COL) if c not in frame.columns]
    if missing:
        raise EvaluationError(f"Khung thiếu cột hệ số nền {missing}; không quy đổi được về nền của ngày đang tính")
    clash = sorted(str(n.get("id")) for n in nodes if n.get("id") in frame.columns or n.get("id") in _INTERNAL_COLUMNS)
    if clash:
        raise EvaluationError(f"Id node {clash} trùng tên cột có sẵn của khung; đổi id node hoặc tên cột")

    if precomputed:
        safe_cut = cut_safe(dag, basis)
        invalid = set(precomputed.keys()) - safe_cut
        if invalid:
            raise ValueError(f"Node {sorted(invalid)} không thuộc cut_safe; không được nạp từ cache")
        for nid, s in precomputed.items():
            if len(s) != frame.height:
                raise EvaluationError(f"Series của node '{nid}' trong precomputed có độ dài {len(s)}, khác {frame.height}")

    if keep:
        safe_cut = cut_safe(dag, basis)
        invalid_keep = set(keep) - safe_cut
        if invalid_keep:
            raise ValueError(f"Node {sorted(invalid_keep)} trong keep không thuộc cut_safe; không thể giữ trong cache")

    targets = set(outputs.values()) | set(keep)
    dag = prune_dag(dag, targets=targets, precomputed=precomputed or ())
    nodes, outputs = dag_parts(dag)

    sched = release_schedule(dag, basis, keep=keep) if release else {}
    keep_set = set(keep) if keep else set()
    output_set = set(outputs.values())

    lazy = frame.lazy().with_columns([
        pl.col(c).forward_fill().backward_fill().over(ENTITY_KEY) for c in (BASIS_PRICE_COL, BASIS_SPLIT_COL)])
    cache: dict[str, Any] = {}
    by_id: dict[Any, dict[str, Any]] = {}

    steps: list[tuple[str, pl.LazyFrame]] = []
    node_id: Any = None
    try:
        for node in nodes:
            node_id = node.get("id")
            if node_id in cache:
                continue
            by_id[node_id] = node
            if precomputed is not None and node_id in precomputed:
                lazy = lazy.with_columns(precomputed[node_id].alias(node_id))
                cache[node_id] = pl.col(node_id)
                if release and sched.get(node_id):
                    lazy = lazy.drop(sched[node_id])
                continue
            entry = _entry(basis, node_id)
            rule = entry.get("rule")
            kind = node.get("kind")

            if kind in ("literal", "field"):
                value = node_expr(node, cache)
                if kind == "field" and entry["cls"] == "HOM":
                    value = _canonical(to_hat(value, entry["p"], entry["q"]))
            elif entry["cls"] != "GEN" and rule != _STATEFUL_RULE:
                value = node_expr(node, cache)
            elif rule != _STATEFUL_RULE and isinstance(rule, str) and rule.startswith(_TS_RULE_PREFIX):
                try:
                    materialised = lazy.collect()
                except Exception as exc:
                    if locate_failure:
                        raise _located(steps, by_id, exc) from exc
                    raise
                tail_days = stack_tail.get(node_id) if stack_tail is not None else None
                if tail_days is None and stack_tail is not None and str(node_id) in stack_tail:
                    tail_days = stack_tail[str(node_id)]
                if tail_days is not None:
                    column = _stacked_node(node, entry, materialised, by_id, basis, cache, max_stack_rows,
                                           stack_chunk_rows, tail_days=tail_days)
                else:
                    column = _stacked_node(node, entry, materialised, by_id, basis, cache, max_stack_rows,
                                           stack_chunk_rows)
                lazy = materialised.with_columns(column.alias(node_id)).lazy()
                steps = []
                cache[node_id] = pl.col(node_id)
                if release and sched.get(node_id):
                    lazy = lazy.drop(sched[node_id])
                continue
            else:
                if rule != _STATEFUL_RULE and _has_own_window(node, entry, basis):
                    raise EvaluationError(
                        f"Operator '{node.get('ref')}' (node '{node_id}') có cửa sổ riêng trên vế phụ thuộc nền nhưng luật "
                        f"nền '{rule}' không đưa nó vào đường xếp chồng; khai luật ts_* cho operator trong registry")
                value = node_expr(node, _seen_children(node, cache, basis, by_id))

            if not isinstance(value, pl.Expr):
                cache[node_id] = value
                continue
            lazy = lazy.with_columns(value.alias(node_id))
            steps.append((node_id, lazy))
            cache[node_id] = pl.col(node_id)
            if release and sched.get(node_id):
                lazy = lazy.drop(sched[node_id])
    except NodeEvaluationError:
        raise
    except ResourceBudgetError as exc:
        exc.node_id = node_id
        raise
    except Exception as exc:
        if locate_failure:
            raise NodeEvaluationError(node_id, _op_of(by_id[node_id]) if node_id in by_id else None, exc) from exc
        raise

    lazy = constant_outputs(lazy, outputs, cache)

    keep_aliases: dict[str, str] = {}
    if keep:
        for k in keep:
            if k in cache and isinstance(cache[k], pl.Expr):
                alias_name = f"_keep_{k}"
                keep_aliases[k] = alias_name
                lazy = lazy.with_columns(pl.col(k).alias(alias_name))

    converted: set[Any] = set()
    for node_id in outputs.values():
        if node_id in converted or not isinstance(cache.get(node_id), pl.Expr):
            continue
        entry = _entry(basis, node_id)
        if entry["cls"] == "HOM":
            lazy = lazy.with_columns(_seen(by_id[node_id], entry).alias(node_id))
            converted.add(node_id)

    try:
        collected = lazy.collect()
    except Exception as exc:
        if locate_failure:
            raise _located(steps, by_id, exc) from exc
        raise

    kept_series: dict[str, pl.Series] = {}
    if keep_aliases:
        for k, alias_name in keep_aliases.items():
            kept_series[k] = collected[alias_name].rename(k)
        collected = collected.drop(list(keep_aliases.values()))

    return collected, kept_series
