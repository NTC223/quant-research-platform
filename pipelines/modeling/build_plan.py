from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

import yaml

DELIVERY_TOKENS = {"backfill", "incremental"}
SUMMARY_COLUMNS = ("mode", "rows_delivered", "rows_refused", "refused_age_max", "rows_new", "rows_changed")


class Selection(NamedTuple):
    standardize: list[str]
    curated: list[str]


@dataclass(frozen=True)
class LoadLogRun:
    source: str
    endpoint: str
    run_date: dt.date
    mode: str
    applied_at: dt.datetime


@dataclass(frozen=True)
class Watermark:
    applied_through: dt.datetime
    run_date: dt.date


@dataclass(frozen=True)
class BuildPlan:
    recompute_from: dt.date | None
    rewrite_floors: dict[str, dict[str, str]]
    applied_through: dt.datetime | None
    empty_warehouse: bool


class SourceGateError(RuntimeError):
    pass


class UnbackfilledEndpointError(RuntimeError):
    def __init__(self, endpoints: list[str]) -> None:
        self.endpoints = list(endpoints)
        super().__init__(
            f"endpoint chưa được ghi bù (column_op), DAG hằng ngày không tự dựng: {', '.join(self.endpoints)}"
        )


def _tokens(mode: str) -> set[str]:
    return {t for t in (mode or "").split("+") if t}


def is_delivery(run: LoadLogRun) -> bool:
    return bool(_tokens(run.mode) & DELIVERY_TOKENS)


def month_start(day: dt.date) -> dt.date:
    return day.replace(day=1)


def load_mart_endpoints(path: Path) -> list[tuple[str, str]]:
    config = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return [(e["source"], e["endpoint"]) for e in config["mart_endpoints"]]


def enabled_endpoints(sources_config: dict[str, Any]) -> set[tuple[str, str]]:
    out = set()
    for source_name, source in (sources_config.get("sources") or {}).items():
        for endpoint_name, endpoint in (source.get("endpoints") or {}).items():
            if endpoint.get("enabled") is True:
                out.add((source_name, endpoint_name))
    return out


def source_gate(runs: Iterable[LoadLogRun], enabled: set[tuple[str, str]], run_date: dt.date,
                allow_missing: set[str]) -> list[str]:
    names = {f"{s}.{e}" for s, e in enabled}
    unknown = sorted(allow_missing - names)
    if unknown:
        raise ValueError(f"allow_missing có tên không phải endpoint enabled: {unknown}")
    present = {f"{r.source}.{r.endpoint}" for r in runs if r.run_date == run_date and is_delivery(r)}
    missing = sorted(names - present)
    blocking = [m for m in missing if m not in allow_missing]
    if blocking:
        raise SourceGateError(f"thiếu lượt nạp ngày {run_date} của: {', '.join(blocking)} -- truyền allow_missing nếu cố ý")
    return [m for m in missing if m in allow_missing]


def selection_for(changed_endpoints: set[str], manifest: dict[str, Any], cold_start: bool = False) -> Selection:
    if not changed_endpoints:
        return Selection(standardize=[], curated=[])

    sources = manifest.get("sources", {})
    nodes = manifest.get("nodes", {})

    target_tables = set()
    for ep in changed_endpoints:
        if ep.startswith("fred."):
            target_tables.add("raw_fred_series_observations")
        elif ep.startswith("sharadar."):
            target_tables.add(f"raw_sharadar_{ep.split('.', 1)[1]}")
        elif ep.startswith("alpaca."):
            target_tables.add(f"raw_alpaca_{ep.split('.', 1)[1]}")
        else:
            target_tables.add(f"raw_{ep.replace('.', '_')}")

    seed_source_ids: set[str] = set()
    for src_id, src_node in sources.items():
        if isinstance(src_node, dict):
            name = src_node.get("name") or src_node.get("identifier") or src_id.split(".")[-1]
            if name in target_tables or src_id.endswith(tuple(f".{t}" for t in target_tables)):
                seed_source_ids.add(src_id)
                seed_source_ids.add(name)
        else:
            if src_id in target_tables or src_id.endswith(tuple(f".{t}" for t in target_tables)):
                seed_source_ids.add(src_id)

    for n_id, n in nodes.items():
        if isinstance(n, dict):
            name = n.get("name") or n_id.split(".")[-1]
            if n.get("resource_type") == "source" and (name in target_tables or n_id.endswith(tuple(f".{t}" for t in target_tables))):
                seed_source_ids.add(n_id)
                seed_source_ids.add(name)

    for t in target_tables:
        seed_source_ids.add(f"source.alpha_lakehouse_dbt.raw.{t}")
        seed_source_ids.add(f"source.raw.{t}")
        seed_source_ids.add(t)

    children: dict[str, list[str]] = defaultdict(list)
    if "child_map" in manifest:
        for parent, kids in manifest["child_map"].items():
            children[parent].extend(kids)

    for n_id, n in nodes.items():
        if isinstance(n, dict):
            n_name = n.get("name", "")
            for parent in (n.get("depends_on") or {}).get("nodes") or []:
                children[parent].append(n_id)
                if n_name:
                    children[parent].append(n_name)
                p_short = parent.split(".")[-1]
                children[p_short].append(n_id)
                if n_name:
                    children[p_short].append(n_name)

    visited: set[str] = set()
    queue = list(seed_source_ids)
    while queue:
        curr = queue.pop(0)
        for child in children.get(curr, []):
            if child not in visited:
                visited.add(child)
                queue.append(child)

    if cold_start:
        visited.update(n_id for n_id, n in nodes.items() if isinstance(n, dict))

    standardize_models: set[str] = set()
    curated_models: set[str] = set()

    for item in visited:
        node = None
        if item in nodes:
            node = nodes[item]
        else:
            for n_id, n in nodes.items():
                if isinstance(n, dict) and (n.get("name") == item or n.get("alias") == item):
                    node = n
                    break
        if not node or not isinstance(node, dict):
            continue
        if node.get("resource_type") != "model":
            continue

        name = node.get("name", "")
        alias = node.get("alias", name)
        tags = set(node.get("tags") or [])
        fqn = node.get("fqn") or []
        schema = node.get("schema", "")

        is_standardize = "layer::standardize" in tags or "standardize" in fqn or schema == "standardize" or name.startswith("std_")
        if is_standardize:
            standardize_models.add(name)

        is_curated = "layer::curated" in tags or "curated" in fqn or schema == "curated" or name.startswith("curated_") or name.startswith("__fam_") or name == "__spine_daily"
        if is_curated:
            if "curated_pit_test" in tags or "curated_pit_test" in fqn or schema == "curated_pit_test" or name.startswith("curated_pit_"):
                continue
            curated_models.add(name)

    CALENDAR_MODELS = {"std_cm_session_calendar", "std_cm_publisher_calendar"}
    for n_id, n in nodes.items():
        if isinstance(n, dict) and n.get("name") in CALENDAR_MODELS:
            standardize_models.add(n["name"])

    return Selection(
        standardize=sorted(standardize_models),
        curated=sorted(curated_models),
    )


def plan_build(runs: list[LoadLogRun], windows: dict[str, dict[str, int]], mart_endpoints: list[tuple[str, str]],
               watermark: Watermark | dict[str, tuple[dt.datetime, dt.date]] | dict[str, Any] | None,
               run_date: dt.date,
               selected_marts: set[str] | list[str] | None = None,
               manifest: dict[str, Any] | None = None) -> BuildPlan:
    runs = list(runs)
    applied_through = max((r.applied_at for r in runs), default=None)
    if watermark is None:
        return BuildPlan(
            recompute_from=None,
            rewrite_floors={},
            applied_through=applied_through,
            empty_warehouse=True,
        )

    def _utc(value: dt.datetime) -> dt.datetime:
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)

    def _is_new_run(r: LoadLogRun) -> bool:
        if isinstance(watermark, Watermark):
            return r.applied_at > watermark.applied_through
        if isinstance(watermark, dict):
            key = f"{r.source}.{r.endpoint}"
            if key not in watermark:
                return True
            wm = watermark[key]
            if isinstance(wm, (tuple, list)):
                wm_applied = wm[0]
            elif isinstance(wm, dict):
                wm_applied = wm.get("applied_at") or wm.get("applied_through")
            else:
                wm_applied = getattr(wm, "applied_through", getattr(wm, "applied_at", None))
            if wm_applied is None:
                return True
            return _utc(r.applied_at) > _utc(wm_applied)
        return True

    new = [r for r in runs if _is_new_run(r)]

    def floor_of(source: str, endpoint: str) -> dt.date | None:
        ep_new = [r for r in new if (r.source, r.endpoint) == (source, endpoint) and is_delivery(r)]
        if not ep_new:
            return None
        if any("backfill" in _tokens(r.mode) for r in ep_new):
            return dt.date(1900, 1, 1)

        first_new = min(r.run_date for r in ep_new)
        window = windows.get(source, {}).get(endpoint)
        if window is None:
            return first_new
        previous = [r.run_date for r in runs
                    if (r.source, r.endpoint) == (source, endpoint) and is_delivery(r) and r.run_date < first_new]
        if not previous:
            return dt.date(1900, 1, 1)
        return max(previous) - dt.timedelta(days=window)

    effective_mart_endpoints = list(mart_endpoints)
    if selected_marts is not None:
        if not selected_marts:
            effective_mart_endpoints = []
        elif manifest is not None:
            from pipelines.modeling.readiness import family_endpoints
            family_eps = family_endpoints(manifest)
            valid_eps = {ep for m in selected_marts for ep in family_eps.get(m, set())}
            effective_mart_endpoints = [
                (s, e) for s, e in mart_endpoints if f"{s}.{e}" in valid_eps
            ]

    unbackfilled: list[str] = []
    mart_floors: list[dt.date] = []
    for source, endpoint in effective_mart_endpoints:
        ep_runs = [r for r in runs if (r.source, r.endpoint) == (source, endpoint) and is_delivery(r)]
        if not ep_runs:
            unbackfilled.append(f"{source}.{endpoint}")
            continue
        floor = floor_of(source, endpoint)
        if floor is not None:
            mart_floors.append(floor)

    if unbackfilled:
        raise UnbackfilledEndpointError(sorted(set(unbackfilled)))

    rewrite_floors: dict[str, dict[str, str]] = {}
    for source, endpoints in windows.items():
        for endpoint in endpoints:
            floor = floor_of(source, endpoint)
            day = month_start(floor) if isinstance(floor, dt.date) else month_start(run_date)
            rewrite_floors.setdefault(source, {})[endpoint] = day.isoformat()
    if mart_floors:
        recompute_from = month_start(min(mart_floors))
    elif selected_marts is not None and not selected_marts:
        recompute_from = None
    else:
        recompute_from = month_start(run_date)
    return BuildPlan(
        recompute_from=recompute_from,
        rewrite_floors=rewrite_floors,
        applied_through=applied_through,
        empty_warehouse=False,
    )


def load_log_summary(rows: list[dict[str, Any]], run_date: dt.date) -> dict[str, dict[str, Any]]:
    return {
        f"{row['source']}.{row['endpoint']}": {c: row.get(c) for c in SUMMARY_COLUMNS}
        for row in rows if row["run_date"] == run_date
    }
