from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
import hashlib
import logging
import os
from typing import Any

import structlog

from alpha_engine.asof_evaluator import (
    _STATEFUL_RULE,
    _TS_RULE_PREFIX,
    _entry,
    cut_safe,
    live_peak,
    prune_dag,
)
from app.services.universe_registry import pool_spec

STACK_CHUNK_ROWS = 3_000_000

logger = structlog.get_logger()
stdlib_logger = logging.getLogger(__name__)


def _get_batch_ram_overhead(overhead: float | None = None) -> float:
    if overhead is not None:
        return overhead
    env_ov = os.environ.get("POOL_BATCH_RAM_OVERHEAD")
    if env_ov is not None:
        try:
            return float(env_ov)
        except ValueError:
            pass
    try:
        return pool_spec().batch_ram_overhead
    except Exception:
        return 15.0


@dataclass(frozen=True)
class BatchPlan:
    batch_no: int
    alpha_ids: list[int]
    node_ids: list[str]
    est_ram_gb: float
    tail_rows: dict[str, int] = field(default_factory=dict)


def _to_alpha_id(k: Any) -> int:
    if isinstance(k, int):
        return k
    s = str(k).strip()
    if s.endswith(".final"):
        s = s[:-6]
    if s.isdigit():
        return int(s)
    digits = "".join(ch for ch in s if ch.isdigit())
    if digits:
        return int(digits)
    try:
        return int(s)
    except ValueError:
        h = hashlib.sha256(s.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "big") % (10**9)


def _resolve_basis(
    merged_dag: dict[str, Any],
    basis: dict[str, dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    if basis is not None:
        return basis
    if "basis" in merged_dag and isinstance(merged_dag["basis"], dict):
        return merged_dag["basis"]
    try:
        from alpha_dsl.registry import default_operator_specs
        from alpha_dsl.basis import classify_dag

        field_basis: dict[str, tuple[int, int]] = {}
        for n in merged_dag.get("nodes", []):
            if n.get("kind") == "field":
                ref = n.get("ref", "")
                field_basis[ref] = (1, 1) if ref in ("close", "open", "high", "low", "vwap") else (0, 0)
        return classify_dag(merged_dag, field_basis, default_operator_specs())
    except Exception:
        fallback: dict[str, dict[str, Any]] = {}
        for n in merged_dag.get("nodes", []):
            nid = n.get("id")
            k = n.get("kind")
            ref = n.get("ref")
            if k == "literal":
                fallback[nid] = {"cls": "INV", "rule": "literal"}
            elif k == "field":
                fallback[nid] = {"cls": "HOM", "rule": "field"}
            else:
                fallback[nid] = {"cls": "GEN", "rule": ref or "unknown"}
        return fallback


def _est_ram_gb(node_count: int, cells: int, overhead: float | None = None) -> float:
    if cells <= 0 or node_count <= 0:
        return 0.0
    overhead = _get_batch_ram_overhead(overhead)
    return (node_count * cells * 8 * overhead) / (1024 ** 3)


def _max_stack_block_leaves(
    dag: dict[str, Any],
    basis: dict[str, dict[str, Any]],
    precomputed: Collection[str] = (),
) -> int | None:
    nodes = dag.get("nodes", [])
    precomputed_set = set(precomputed) | {str(x) for x in precomputed}

    stacked_nodes = []
    for n in nodes:
        nid = n["id"]
        if nid in precomputed_set or str(nid) in precomputed_set:
            continue
        entry = _entry(basis, nid if nid in basis else str(nid))
        rule = entry.get("rule")
        if (
            entry.get("cls") == "GEN"
            and rule != _STATEFUL_RULE
            and isinstance(rule, str)
            and rule.startswith(_TS_RULE_PREFIX)
        ):
            stacked_nodes.append(n)

    if not stacked_nodes:
        return None

    scalar_constants: set[Any] = set()
    for node in nodes:
        nid = node["id"]
        kind = node.get("kind")
        matrix = node.get("value_type") == "NUMERIC_MATRIX"
        if kind == "literal":
            if not matrix:
                scalar_constants.add(nid)
                scalar_constants.add(str(nid))
        elif kind in ("binary", "unary", "call", "ternary"):
            children = node.get("children", [])
            if children and all((c in scalar_constants or str(c) in scalar_constants) for c in children) and not matrix:
                scalar_constants.add(nid)
                scalar_constants.add(str(nid))

    by_id: dict[Any, dict[str, Any]] = {}
    for n in nodes:
        if "id" in n:
            by_id[n["id"]] = n
            by_id[str(n["id"])] = n

    max_leaves = 0
    for s in stacked_nodes:
        members: set[Any] = set()
        leaves: set[str] = set()
        todo = [s["id"]]
        while todo:
            curr_id = todo.pop()
            if curr_id in members or str(curr_id) in members:
                continue
            members.add(curr_id)
            members.add(str(curr_id))

            curr_node = by_id.get(curr_id) or by_id.get(str(curr_id))
            if not curr_node:
                continue

            for child_id in curr_node.get("children", []):
                if child_id in scalar_constants or str(child_id) in scalar_constants:
                    continue
                if child_id in precomputed_set or str(child_id) in precomputed_set:
                    leaves.add(str(child_id))
                    continue
                child_entry = _entry(basis, child_id if child_id in basis else str(child_id))
                if child_entry.get("cls") == "GEN":
                    todo.append(child_id)
                else:
                    leaves.add(str(child_id))

        if len(leaves) > max_leaves:
            max_leaves = len(leaves)

    return max_leaves


def batch_safe_nodes(
    nodes: Collection[str],
    safe_nodes: set[str],
    precomputed: Collection[str] = (),
) -> set[str]:
    precomputed_set = {str(x) for x in precomputed}
    return {str(nid) for nid in nodes if str(nid) in safe_nodes and str(nid) not in precomputed_set}


def _calc_w_stack(
    dag: dict[str, Any],
    basis: dict[str, dict[str, Any]],
    *,
    precomputed: Collection[str] = (),
    cells: int,
    n_symbols: int | None = None,
    days: int | None = None,
    stack_tail: dict[str, int] | None = None,
) -> int:
    nodes = dag.get("nodes", [])
    precomputed_set = set(precomputed) | {str(x) for x in precomputed}

    stacked_nodes = []
    for n in nodes:
        nid = n["id"]
        if nid in precomputed_set or str(nid) in precomputed_set:
            continue
        entry = _entry(basis, nid if nid in basis else str(nid))
        rule = entry.get("rule")
        if (
            entry.get("cls") == "GEN"
            and rule != _STATEFUL_RULE
            and isinstance(rule, str)
            and rule.startswith(_TS_RULE_PREFIX)
        ):
            stacked_nodes.append(n)

    if not stacked_nodes:
        return 0

    scalar_constants: set[Any] = set()
    for node in nodes:
        nid = node["id"]
        kind = node.get("kind")
        matrix = node.get("value_type") == "NUMERIC_MATRIX"
        if kind == "literal":
            if not matrix:
                scalar_constants.add(nid)
                scalar_constants.add(str(nid))
        elif kind in ("binary", "unary", "call", "ternary"):
            children = node.get("children", [])
            if children and all((c in scalar_constants or str(c) in scalar_constants) for c in children) and not matrix:
                scalar_constants.add(nid)
                scalar_constants.add(str(nid))

    by_id: dict[Any, dict[str, Any]] = {}
    for n in nodes:
        if "id" in n:
            by_id[n["id"]] = n
            by_id[str(n["id"])] = n

    if n_symbols is not None and days is not None:
        n_sym = n_symbols
        d_days = days
    elif n_symbols is not None:
        n_sym = n_symbols
        d_days = max(1, cells // n_sym) if cells > 0 else 1
    elif days is not None:
        d_days = days
        n_sym = max(1, cells // d_days) if cells > 0 else 1
    else:
        n_sym = None
        d_days = None

    max_w_stack = 0
    for s in stacked_nodes:
        members: set[Any] = set()
        leaves: set[str] = set()
        todo = [s["id"]]
        while todo:
            curr_id = todo.pop()
            if curr_id in members or str(curr_id) in members:
                continue
            members.add(curr_id)
            members.add(str(curr_id))

            curr_node = by_id.get(curr_id) or by_id.get(str(curr_id))
            if not curr_node:
                continue

            for child_id in curr_node.get("children", []):
                if child_id in scalar_constants or str(child_id) in scalar_constants:
                    continue
                if child_id in precomputed_set or str(child_id) in precomputed_set:
                    leaves.add(str(child_id))
                    continue
                child_entry = _entry(basis, child_id if child_id in basis else str(child_id))
                if child_entry.get("cls") == "GEN":
                    todo.append(child_id)
                else:
                    leaves.add(str(child_id))

        if n_sym is None and d_days is None:
            block_rows = STACK_CHUNK_ROWS
        else:
            ts_nodes = 0
            for m in members:
                m_entry = _entry(basis, m if m in basis else str(m))
                m_rule = m_entry.get("rule")
                if isinstance(m_rule, str) and m_rule.startswith(_TS_RULE_PREFIX):
                    ts_nodes += 1
            s_entry = _entry(basis, s["id"] if s["id"] in basis else str(s["id"]))
            window = int(s_entry.get("lb") or 0) + ts_nodes

            tail_k = None
            if stack_tail:
                tail_k = stack_tail.get(s["id"])
                if tail_k is None:
                    tail_k = stack_tail.get(str(s["id"]))
            if tail_k is not None:
                ngay_nen = min(d_days, max(1, int(tail_k)))
            else:
                ngay_nen = d_days

            rows_per_day = n_sym * (window + 1)
            chunk_days = max(1, STACK_CHUNK_ROWS // rows_per_day)
            block_rows = min(chunk_days, ngay_nen) * rows_per_day

        node_w_stack = block_rows * (len(leaves) + 6) * 8
        if node_w_stack > max_w_stack:
            max_w_stack = node_w_stack

    return max_w_stack


def est_subgraph_ram_gb(
    merged_dag: dict[str, Any],
    targets: Collection[str],
    *,
    keep_extra: Collection[str] = (),
    precomputed: Collection[str] = (),
    cells: int,
    grid_cols: int = 0,
    basis: dict[str, dict[str, Any]] | None = None,
    ram_overhead: float | None = None,
    n_symbols: int | None = None,
    days: int | None = None,
    stack_tail: dict[str, int] | None = None,
) -> float:
    resolved_basis = _resolve_basis(merged_dag, basis)
    ram_overhead = _get_batch_ram_overhead(ram_overhead)

    targets_set = {str(x) for x in targets}
    keep_set = targets_set | {str(x) for x in keep_extra}

    pruned = prune_dag(merged_dag, targets=keep_set, precomputed=precomputed)
    peak = live_peak(pruned, resolved_basis, keep=keep_set, precomputed=precomputed)

    w_stack = _calc_w_stack(
        pruned,
        resolved_basis,
        precomputed=precomputed,
        cells=cells,
        n_symbols=n_symbols,
        days=days,
        stack_tail=stack_tail,
    )

    est_bytes = (peak + grid_cols) * cells * 8 + w_stack
    return (est_bytes * ram_overhead) / (1024 ** 3)


def oversize_alphas(
    merged_dag: dict[str, Any],
    alpha_outputs: dict[Any, str],
    *,
    cells: int,
    grid_cols: int = 0,
    ram_gb: float,
    basis: dict[str, dict[str, Any]] | None = None,
    ram_overhead: float | None = None,
    n_symbols: int | None = None,
    days: int | None = None,
    stack_tail: dict[str, int] | None = None,
) -> dict[int, float]:
    resolved_basis = _resolve_basis(merged_dag, basis)
    ram_overhead = _get_batch_ram_overhead(ram_overhead)
    safe_nodes = cut_safe(merged_dag, resolved_basis)

    result: dict[int, float] = {}
    for k, out_node in alpha_outputs.items():
        aid = _to_alpha_id(k)
        sub_dag = prune_dag(merged_dag, targets=[str(out_node)], precomputed=[])
        sub_nodes = {str(n["id"]) for n in sub_dag.get("nodes", [])}
        sub_safe = batch_safe_nodes(sub_nodes, safe_nodes, precomputed=[])
        est = est_subgraph_ram_gb(
            merged_dag,
            targets=[str(out_node)],
            keep_extra=sub_safe,
            precomputed=[],
            cells=cells,
            grid_cols=grid_cols,
            basis=resolved_basis,
            ram_overhead=ram_overhead,
            n_symbols=n_symbols,
            days=days,
            stack_tail=stack_tail,
        )
        if est > ram_gb:
            result[aid] = est
    return result


def plan_waves(
    merged_dag: dict[str, Any],
    shared_nodes: list[str],
    *,
    cells: int,
    grid_cols: int = 0,
    ram_gb: float,
    basis: dict[str, dict[str, Any]] | None = None,
    ram_overhead: float | None = None,
    n_symbols: int | None = None,
    days: int | None = None,
    stack_tail: dict[str, int] | None = None,
) -> list[list[str]]:
    if not shared_nodes:
        return []

    resolved_basis = _resolve_basis(merged_dag, basis)
    ram_overhead = _get_batch_ram_overhead(ram_overhead)

    waves: list[list[str]] = []
    precomputed: list[str] = []
    current_wave: list[str] = []

    for node in shared_nodes:
        cand_targets = current_wave + [node]
        est = est_subgraph_ram_gb(
            merged_dag,
            targets=cand_targets,
            precomputed=precomputed,
            cells=cells,
            grid_cols=grid_cols,
            basis=resolved_basis,
            ram_overhead=ram_overhead,
            n_symbols=n_symbols,
            days=days,
            stack_tail=stack_tail,
        )
        if est <= ram_gb:
            current_wave.append(node)
        else:
            if not current_wave:
                waves.append([node])
                precomputed.append(node)
                current_wave = []
            else:
                waves.append(current_wave)
                precomputed.extend(current_wave)
                est_single = est_subgraph_ram_gb(
                    merged_dag,
                    targets=[node],
                    precomputed=precomputed,
                    cells=cells,
                    grid_cols=grid_cols,
                    basis=resolved_basis,
                    ram_overhead=ram_overhead,
                    n_symbols=n_symbols,
                    days=days,
                    stack_tail=stack_tail,
                )
                if est_single > ram_gb:
                    waves.append([node])
                    precomputed.append(node)
                    current_wave = []
                else:
                    current_wave = [node]

    if current_wave:
        waves.append(current_wave)

    return waves


@dataclass
class _Cluster:
    alpha_ids: list[int]
    nodes: set[str]
    fields: set[str]
    ram: float


def _traverse_alpha(
    out_node: str,
    shared_set: set[str],
    todo: set[str],
    by_id: dict[str, dict[str, Any]],
) -> tuple[set[str], set[str]]:
    rem_nodes: set[str] = set()
    req_fields: set[str] = set()
    visited: set[str] = set()
    stack = [out_node]

    while stack:
        curr = stack.pop()
        if curr in visited:
            continue
        visited.add(curr)

        if curr in shared_set:
            continue

        if curr in todo:
            rem_nodes.add(curr)

        node_dict = by_id.get(curr)
        if node_dict:
            if node_dict.get("kind") == "field":
                req_fields.add(curr)
            for cid in node_dict.get("children", []):
                stack.append(str(cid))

    return rem_nodes, req_fields


def plan_batches(
    merged_dag: dict[str, Any],
    alpha_outputs: dict[Any, str],
    todo: set[str],
    *,
    cells: int,
    ram_gb: float,
    grid_cols: int = 0,
    basis: dict[str, dict[str, Any]] | None = None,
    ram_overhead: float | None = None,
    n_symbols: int | None = None,
    days: int | None = None,
    stack_tail: dict[str, int] | None = None,
) -> tuple[list[str], list[BatchPlan]]:
    if not alpha_outputs:
        return [], []

    ram_overhead = _get_batch_ram_overhead(ram_overhead)

    dag_nodes = merged_dag.get("nodes", [])
    dag_node_order = [str(n["id"]) for n in dag_nodes]
    by_id = {str(n["id"]): n for n in dag_nodes}

    resolved_basis = _resolve_basis(merged_dag, basis)
    safe_nodes = cut_safe(merged_dag, resolved_basis)

    alpha_list: list[tuple[int, str]] = sorted(
        [(_to_alpha_id(k), str(out_node)) for k, out_node in alpha_outputs.items()],
        key=lambda item: (item[0], item[1]),
    )
    alpha_ids = [aid for aid, _ in alpha_list]
    alpha_outputs_map = dict(alpha_list)

    def _compute_clusters(shared: set[str]) -> tuple[dict[int, set[str]], dict[int, set[str]], list[_Cluster]]:
        alpha_rem: dict[int, set[str]] = {}
        alpha_fields: dict[int, set[str]] = {}
        for aid, out_node in alpha_list:
            rem, fields = _traverse_alpha(out_node, shared, todo, by_id)
            alpha_rem[aid] = rem
            alpha_fields[aid] = fields

        node_to_alphas: dict[str, list[int]] = {}
        for aid in alpha_ids:
            for nid in sorted(alpha_rem[aid]):
                node_to_alphas.setdefault(nid, []).append(aid)

        parent = {aid: aid for aid in alpha_ids}

        def find(i: int) -> int:
            if parent[i] != i:
                parent[i] = find(parent[i])
            return parent[i]

        def union(i: int, j: int) -> None:
            pi, pj = find(i), find(j)
            if pi != pj:
                if pi < pj:
                    parent[pj] = pi
                else:
                    parent[pi] = pj

        for nid in dag_node_order:
            if by_id.get(nid, {}).get("kind") == "literal":
                continue
            aids = node_to_alphas.get(nid)
            if aids and len(aids) > 1:
                first = aids[0]
                for other in aids[1:]:
                    union(first, other)

        clusters_map: dict[int, list[int]] = {}
        for aid in alpha_ids:
            clusters_map.setdefault(find(aid), []).append(aid)

        clusters: list[_Cluster] = []
        for root in sorted(clusters_map.keys()):
            c_aids = sorted(clusters_map[root])
            c_nodes: set[str] = set()
            c_fields: set[str] = set()
            for aid in c_aids:
                c_nodes |= alpha_rem[aid]
                c_fields |= alpha_fields[aid]
            c_targets = [alpha_outputs_map[aid] for aid in c_aids]
            c_safe = batch_safe_nodes(c_nodes, safe_nodes, precomputed=shared)
            ram = est_subgraph_ram_gb(
                merged_dag,
                targets=c_targets,
                keep_extra=c_safe,
                precomputed=shared,
                cells=cells,
                grid_cols=grid_cols,
                basis=resolved_basis,
                ram_overhead=ram_overhead,
                n_symbols=n_symbols,
                days=days,
                stack_tail=stack_tail,
            )
            clusters.append(_Cluster(alpha_ids=c_aids, nodes=c_nodes, fields=c_fields, ram=ram))
        return alpha_rem, alpha_fields, clusters

    shared_set: set[str] = set()

    while True:
        alpha_rem, alpha_fields, clusters = _compute_clusters(shared_set)
        if not clusters:
            break

        oversize = [c for c in clusters if c.ram > ram_gb]
        if not oversize:
            break

        oversize.sort(key=lambda c: (-c.ram, min(c.alpha_ids) if c.alpha_ids else 0))

        best_candidate: str | None = None

        for c in oversize:
            candidate_counts: dict[str, int] = {}
            for aid in c.alpha_ids:
                for nid in sorted(alpha_rem[aid]):
                    if nid in safe_nodes and nid in todo and nid not in shared_set:
                        candidate_counts[nid] = candidate_counts.get(nid, 0) + 1

            valid_candidates = [
                (cnt, nid) for nid, cnt in candidate_counts.items() if cnt >= 2
            ]
            if valid_candidates:
                valid_candidates.sort(key=lambda item: (-item[0], str(item[1])))
                best_candidate = valid_candidates[0][1]
                break

        if best_candidate is None:
            break

        shared_set.add(best_candidate)

    shared_nodes = [nid for nid in dag_node_order if nid in shared_set]

    alpha_rem, alpha_fields, final_clusters = _compute_clusters(shared_set)

    effective_clusters: list[_Cluster] = []
    for c in final_clusters:
        if c.ram > ram_gb and len(c.alpha_ids) > 1:
            alpha_rams: list[tuple[float, int]] = []
            for aid in c.alpha_ids:
                a_safe = batch_safe_nodes(alpha_rem[aid], safe_nodes, precomputed=shared_set)
                a_ram = est_subgraph_ram_gb(
                    merged_dag,
                    targets=[alpha_outputs_map[aid]],
                    keep_extra=a_safe,
                    precomputed=shared_set,
                    cells=cells,
                    grid_cols=grid_cols,
                    basis=resolved_basis,
                    ram_overhead=ram_overhead,
                    n_symbols=n_symbols,
                    days=days,
                    stack_tail=stack_tail,
                )
                alpha_rams.append((a_ram, aid))
            alpha_rams.sort(key=lambda item: (-item[0], item[1]))

            sub_clusters: list[_Cluster] = []
            for a_ram, aid in alpha_rams:
                placed = False
                for sc in sub_clusters:
                    cand_aids = sc.alpha_ids + [aid]
                    cand_targets = [alpha_outputs_map[a] for a in cand_aids]
                    cand_nodes = sc.nodes | alpha_rem[aid]
                    cand_safe = batch_safe_nodes(cand_nodes, safe_nodes, precomputed=shared_set)
                    cand_ram = est_subgraph_ram_gb(
                        merged_dag,
                        targets=cand_targets,
                        keep_extra=cand_safe,
                        precomputed=shared_set,
                        cells=cells,
                        grid_cols=grid_cols,
                        basis=resolved_basis,
                        ram_overhead=ram_overhead,
                        n_symbols=n_symbols,
                        days=days,
                        stack_tail=stack_tail,
                    )
                    if cand_ram <= ram_gb:
                        sc.alpha_ids.append(aid)
                        sc.nodes |= alpha_rem[aid]
                        sc.fields |= alpha_fields[aid]
                        sc.ram = cand_ram
                        placed = True
                        break
                if not placed:
                    sub_clusters.append(
                        _Cluster(
                            alpha_ids=[aid],
                            nodes=set(alpha_rem[aid]),
                            fields=set(alpha_fields[aid]),
                            ram=a_ram,
                        )
                    )
            for sc in sub_clusters:
                sc.alpha_ids.sort()
            effective_clusters.extend(sub_clusters)
        else:
            effective_clusters.append(c)

    effective_clusters.sort(key=lambda c: (-c.ram, min(c.alpha_ids) if c.alpha_ids else 0))

    batches: list[BatchPlan] = []
    open_batches: list[dict[str, Any]] = []

    for c in effective_clusters:
        if c.ram > ram_gb:
            logger.warning(
                "oversize_cluster_own_batch",
                alpha_ids=sorted(c.alpha_ids),
                est_ram_gb=round(c.ram, 4),
                ram_gb=ram_gb,
            )
            stdlib_logger.warning(
                "Oversize cluster with alpha_ids %s exceeds ram_gb (est: %.4f GB, budget: %.4f GB)",
                sorted(c.alpha_ids),
                c.ram,
                ram_gb,
            )
            batch_no = len(batches) + 1
            node_ids = [nid for nid in dag_node_order if nid in c.nodes]
            batches.append(
                BatchPlan(
                    batch_no=batch_no,
                    alpha_ids=sorted(c.alpha_ids),
                    node_ids=node_ids,
                    est_ram_gb=round(c.ram, 6),
                )
            )
        else:
            placed = False
            for ob in open_batches:
                comb_aids = ob["alpha_ids"] + c.alpha_ids
                comb_targets = [alpha_outputs_map[aid] for aid in comb_aids]
                comb_nodes = ob["nodes"] | c.nodes
                comb_safe = batch_safe_nodes(comb_nodes, safe_nodes, precomputed=shared_set)
                comb_ram = est_subgraph_ram_gb(
                    merged_dag,
                    targets=comb_targets,
                    keep_extra=comb_safe,
                    precomputed=shared_set,
                    cells=cells,
                    grid_cols=grid_cols,
                    basis=resolved_basis,
                    ram_overhead=ram_overhead,
                    n_symbols=n_symbols,
                    days=days,
                    stack_tail=stack_tail,
                )
                if comb_ram <= ram_gb:
                    ob["alpha_ids"].extend(c.alpha_ids)
                    ob["nodes"] |= c.nodes
                    ob["fields"] |= c.fields
                    ob["ram"] = comb_ram
                    placed = True
                    break
            if not placed:
                open_batches.append(
                    {
                        "alpha_ids": list(c.alpha_ids),
                        "nodes": set(c.nodes),
                        "fields": set(c.fields),
                        "ram": c.ram,
                    }
                )

    for ob in open_batches:
        batch_no = len(batches) + 1
        node_ids = [nid for nid in dag_node_order if nid in ob["nodes"]]
        batches.append(
            BatchPlan(
                batch_no=batch_no,
                alpha_ids=sorted(ob["alpha_ids"]),
                node_ids=node_ids,
                est_ram_gb=round(ob["ram"], 6),
            )
        )

    return shared_nodes, batches
