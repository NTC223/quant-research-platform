from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import yaml

_TIMESERIES = {"echarts_timeseries_line", "echarts_timeseries_bar", "echarts_area"}
_TABLE = {"table"}
SUPPORTED_VIZ = _TIMESERIES | _TABLE
_TIME_GRAINS = {"P1D", "P1W", "P1M", "P3M", "P1Y"}
GRID_COLUMNS = 12


@dataclass(frozen=True)
class ChartSpec:
    name: str
    dataset: str
    viz_type: str
    metrics: tuple[Any, ...]
    groupby: tuple[str, ...] = ()
    x_axis: str | None = None
    time_grain: str = "P1M"
    time_range: str = "No filter"
    where: tuple[str, ...] = ()
    row_limit: int = 1000
    width: int = 6
    height: int = 40
    description: str = ""
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DashboardSpec:
    slug: str
    title: str
    description: str
    charts: tuple[ChartSpec, ...]


def _check_sql(owner: str, expr: str) -> None:
    if ";" in expr:
        raise ValueError(f"{owner}: biểu thức SQL không được chứa ';' ({expr!r})")


def _chart(entry: Mapping[str, Any], datasets: set[str]) -> ChartSpec:
    name = entry["name"]
    if entry["dataset"] not in datasets:
        raise ValueError(f"{name}: dataset {entry['dataset']!r} không có trong datasets.yaml")
    if entry["viz_type"] not in SUPPORTED_VIZ:
        raise ValueError(f"{name}: viz_type {entry['viz_type']!r} chưa hỗ trợ, chọn trong {sorted(SUPPORTED_VIZ)}")
    metrics = tuple(entry.get("metrics") or ())
    if not metrics:
        raise ValueError(f"{name}: cần ít nhất một metric (khoá metrics)")
    for m in metrics:
        if isinstance(m, str):
            continue
        if not isinstance(m, Mapping) or not m.get("label") or not m.get("sql"):
            raise ValueError(f"{name}: metric ad-hoc phải có label và sql, nhận {m!r}")
        _check_sql(name, m["sql"])
    where = tuple(entry.get("where") or ())
    for w in where:
        _check_sql(name, w)
    width = int(entry.get("width", 6))
    if not 1 <= width <= GRID_COLUMNS:
        raise ValueError(f"{name}: width phải trong 1..{GRID_COLUMNS}, nhận {width}")
    grain = entry.get("time_grain", "P1M")
    if grain not in _TIME_GRAINS:
        raise ValueError(f"{name}: time_grain phải là {sorted(_TIME_GRAINS)}, nhận {grain!r}")
    return ChartSpec(
        name=name,
        dataset=entry["dataset"],
        viz_type=entry["viz_type"],
        metrics=metrics,
        groupby=tuple(entry.get("groupby") or ()),
        x_axis=entry.get("x_axis"),
        time_grain=grain,
        time_range=entry.get("time_range", "No filter"),
        where=where,
        row_limit=int(entry.get("row_limit", 1000)),
        width=width,
        height=int(entry.get("height", 40)),
        description=str(entry.get("description") or "").strip(),
        extra=dict(entry.get("extra") or {}),
    )


def load_dashboards(root: Path, datasets: set[str]) -> list[DashboardSpec]:
    doc = yaml.safe_load((Path(root) / "dashboards.yaml").read_text(encoding="utf-8"))
    entries = doc.get("dashboards") or []

    slugs = [e["slug"] for e in entries]
    dupes = sorted({s for s in slugs if slugs.count(s) > 1})
    if dupes:
        raise ValueError(f"slug dashboard trùng trong dashboards.yaml: {dupes}")

    dashboards: list[DashboardSpec] = []
    seen: set[str] = set()
    for e in entries:
        charts = []
        for c in e.get("charts") or []:
            if c["name"] in seen:
                raise ValueError(f"tên chart trùng trong dashboards.yaml: {c['name']!r}")
            seen.add(c["name"])
            charts.append(_chart(c, datasets))
        dashboards.append(
            DashboardSpec(
                slug=e["slug"],
                title=e["title"],
                description=str(e.get("description") or "").strip(),
                charts=tuple(charts),
            )
        )
    return dashboards


def _metric(m: Any) -> Any:
    if isinstance(m, str):
        return m
    return {
        "expressionType": "SQL",
        "sqlExpression": m["sql"],
        "label": m["label"],
        "hasCustomLabel": True,
        "optionName": "metric_" + hashlib.md5(m["label"].encode("utf-8")).hexdigest()[:8],
    }


def chart_params(spec: ChartSpec, datasource_id: int, main_dttm_col: str) -> dict[str, Any]:
    adhoc: list[dict[str, Any]] = []
    params: dict[str, Any] = {
        "datasource": f"{datasource_id}__table",
        "viz_type": spec.viz_type,
        "metrics": [_metric(m) for m in spec.metrics],
        "groupby": list(spec.groupby),
        "row_limit": spec.row_limit,
    }
    if spec.viz_type in _TIMESERIES:
        x_axis = spec.x_axis or main_dttm_col
        params["x_axis"] = x_axis
        params["time_grain_sqla"] = spec.time_grain
        params["x_axis_sort_asc"] = True
        params["show_legend"] = True
        params["rich_tooltip"] = True
        if x_axis == main_dttm_col:
            adhoc.append(
                {
                    "expressionType": "SIMPLE",
                    "clause": "WHERE",
                    "subject": x_axis,
                    "operator": "TEMPORAL_RANGE",
                    "comparator": spec.time_range,
                }
            )
    elif spec.viz_type in _TABLE:
        params["query_mode"] = "aggregate"
        params["order_desc"] = True
        params["table_timestamp_format"] = "smart_date"
    for w in spec.where:
        adhoc.append({"expressionType": "SQL", "clause": "WHERE", "sqlExpression": w})
    params["adhoc_filters"] = adhoc
    params.update(spec.extra)
    return params


def dashboard_layout(dash: DashboardSpec, chart_ids: Mapping[str, int]) -> dict[str, Any]:
    layout: dict[str, Any] = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
        "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
        "HEADER_ID": {"type": "HEADER", "id": "HEADER_ID", "meta": {"text": dash.title}},
    }
    row_id: str | None = None
    used = 0
    n_rows = 0
    for chart in dash.charts:
        if row_id is None or used + chart.width > GRID_COLUMNS:
            n_rows += 1
            row_id = f"ROW-{dash.slug}-{n_rows}"
            layout[row_id] = {
                "type": "ROW",
                "id": row_id,
                "children": [],
                "parents": ["ROOT_ID", "GRID_ID"],
                "meta": {"background": "BACKGROUND_TRANSPARENT"},
            }
            layout["GRID_ID"]["children"].append(row_id)
            used = 0
        chart_key = f"CHART-{dash.slug}-{chart_ids[chart.name]}"
        layout[chart_key] = {
            "type": "CHART",
            "id": chart_key,
            "children": [],
            "parents": ["ROOT_ID", "GRID_ID", row_id],
            "meta": {
                "chartId": chart_ids[chart.name],
                "sliceName": chart.name,
                "width": chart.width,
                "height": chart.height,
            },
        }
        layout[row_id]["children"].append(chart_key)
        used += chart.width
    return layout
