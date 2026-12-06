from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from typing import Any

from alpha_engine.iceberg_reader import ENGINE_MARTS, _get_table_key, _mart_of

IMPLICIT_FAMILIES: frozenset[str] = frozenset({"price", "universe"})
GROUP_NEUTRALIZATIONS: frozenset[str] = frozenset({"sector", "industry"})

TABLE_TO_FAMILY: dict[str, str] = {tbl: fam for fam, tbl in ENGINE_MARTS.items()}
for fam, tbl in ENGINE_MARTS.items():
    short = tbl.split(".")[-1]
    TABLE_TO_FAMILY[short] = fam
    TABLE_TO_FAMILY[fam] = fam


def fam_of_nodes(dag: dict[str, Any], mart_of: Callable[[str], str | None]) -> dict[str, frozenset[str]]:
    nodes = dag.get("nodes", [])
    fam_map: dict[str, frozenset[str]] = {}

    for node in nodes:
        nid = node.get("id")
        kind = node.get("kind")
        if kind == "field":
            ref = node.get("ref", "")
            mart = mart_of(ref)
            leaves = {mart} if mart else set()
        else:
            leaves = set()
            for child_id in node.get("children", []):
                if child_id not in fam_map:
                    raise KeyError(f"Node con '{child_id}' chưa có trong fam_map; DAG lệch topo hoặc thiếu node")
                leaves |= fam_map[child_id]

        fam_map[nid] = frozenset(leaves | IMPLICIT_FAMILIES)

    return fam_map


def node_ready(fam: frozenset[str], ready_through: dict[str, dt.date], d: dt.date) -> bool:
    for f in fam:
        rt = ready_through.get(f)
        if rt is None or rt < d:
            return False
    return True


def alpha_ready(
    fam_final: frozenset[str],
    neutralization: str | None,
    ready_through: dict[str, dt.date],
    d: dt.date,
) -> bool:
    needed = set(fam_final)
    if neutralization in GROUP_NEUTRALIZATIONS:
        needed.add("group")
    return node_ready(frozenset(needed), ready_through, d)


def ready_through_by_family(build: Any) -> dict[str, dt.date]:
    if build is None:
        return {}
    rt_raw = getattr(build, "ready_through", None)
    if rt_raw is None and isinstance(build, dict):
        rt_raw = build.get("ready_through", {})
    if not isinstance(rt_raw, dict):
        return {}

    by_fam: dict[str, dt.date] = {}
    for fam, table_name in ENGINE_MARTS.items():
        val = _get_table_key(rt_raw, table_name)
        if val is not None:
            by_fam[fam] = val
    return by_fam


def ready_through_by_field(
    build: Any,
    fields: Iterable[str],
    *,
    mart_of: Callable[[str], str | None] | None = None,
) -> dict[str, dt.date]:
    if build is None:
        return {}
    fam_rt = ready_through_by_family(build)
    by_field: dict[str, dt.date] = {}

    for f in fields:
        mart_name: str | None = None
        if mart_of is not None:
            mart_name = mart_of(f)
        if mart_name is None:
            try:
                mart_name = _mart_of(f)
            except Exception:
                mart_name = None

        if mart_name is not None:
            fam = TABLE_TO_FAMILY.get(mart_name, TABLE_TO_FAMILY.get(mart_name.split(".")[-1], mart_name))
            if fam in fam_rt:
                by_field[f] = fam_rt[fam]
        elif f in TABLE_TO_FAMILY:
            fam = TABLE_TO_FAMILY[f]
            if fam in fam_rt:
                by_field[f] = fam_rt[fam]

    return by_field

