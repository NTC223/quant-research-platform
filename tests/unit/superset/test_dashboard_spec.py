from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
BOOTSTRAP_DIR = REPO / "k8s" / "charts" / "superset" / "bootstrap"
sys.path.insert(0, str(BOOTSTRAP_DIR))

from dashboard_spec import (  # noqa: E402
    ChartSpec,
    DashboardSpec,
    chart_params,
    dashboard_layout,
    load_dashboards,
)
from dataset_spec import load_specs  # noqa: E402

DATASETS = {s.name: s for s in load_specs(BOOTSTRAP_DIR)}


def _write(tmp_path: Path, doc: dict) -> Path:
    (tmp_path / "dashboards.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
    return tmp_path


def _chart(**over) -> dict:
    base = {
        "name": "c1",
        "dataset": "ds_daily_price",
        "viz_type": "echarts_timeseries_line",
        "metrics": [{"label": "Giá", "sql": "MAX(raw_close)"}],
    }
    base.update(over)
    return base


def _doc(*charts: dict, slug: str = "d1") -> dict:
    return {"dashboards": [{"slug": slug, "title": "D", "description": "mô tả", "charts": list(charts)}]}


def test_real_file_loads_and_references_known_datasets():
    dashboards = load_dashboards(BOOTSTRAP_DIR, set(DATASETS))
    assert len(dashboards) == 3
    charts = [c for d in dashboards for c in d.charts]
    assert 12 <= len(charts) <= 20
    assert {c.dataset for c in charts} <= set(DATASETS)


def test_real_file_has_no_anonymous_subquery_or_semicolon():
    for d in load_dashboards(BOOTSTRAP_DIR, set(DATASETS)):
        for c in d.charts:
            exprs = list(c.where) + [m["sql"] for m in c.metrics if not isinstance(m, str)]
            for expr in exprs:
                assert ";" not in expr, (c.name, expr)
                assert "select" not in expr.lower(), (c.name, expr)


def test_real_file_saved_metrics_exist_on_dataset():
    for d in load_dashboards(BOOTSTRAP_DIR, set(DATASETS)):
        for c in d.charts:
            saved = {m.name for m in DATASETS[c.dataset].metrics} | {"count"}
            for m in c.metrics:
                if isinstance(m, str):
                    assert m in saved, f"{c.name}: metric {m} không có trên {c.dataset}"


def test_real_file_group_and_x_columns_exist_in_dataset_sql():
    for d in load_dashboards(BOOTSTRAP_DIR, set(DATASETS)):
        for c in d.charts:
            sql = DATASETS[c.dataset].sql
            cols = list(c.groupby) + ([c.x_axis] if c.x_axis else [])
            for col in cols:
                assert col in sql, f"{c.name}: cột {col} không có trong SQL của {c.dataset}"


def test_unknown_dataset_rejected(tmp_path):
    root = _write(tmp_path, _doc(_chart(dataset="ds_khong_co")))
    with pytest.raises(ValueError, match="ds_khong_co"):
        load_dashboards(root, set(DATASETS))


def test_duplicate_chart_name_across_dashboards_rejected(tmp_path):
    doc = _doc(_chart(name="trung"))
    doc["dashboards"].append({"slug": "d2", "title": "E", "charts": [_chart(name="trung")]})
    with pytest.raises(ValueError, match="trung"):
        load_dashboards(_write(tmp_path, doc), set(DATASETS))


def test_duplicate_slug_rejected(tmp_path):
    doc = _doc(_chart(name="a"))
    doc["dashboards"].append({"slug": "d1", "title": "E", "charts": [_chart(name="b")]})
    with pytest.raises(ValueError, match="d1"):
        load_dashboards(_write(tmp_path, doc), set(DATASETS))


def test_unsupported_viz_type_rejected(tmp_path):
    with pytest.raises(ValueError, match="viz_type"):
        load_dashboards(_write(tmp_path, _doc(_chart(viz_type="sunburst_v2"))), set(DATASETS))


def test_semicolon_in_expression_rejected(tmp_path):
    root = _write(tmp_path, _doc(_chart(where=["a = 1; drop table x"])))
    with pytest.raises(ValueError, match=";"):
        load_dashboards(root, set(DATASETS))


def test_width_out_of_range_rejected(tmp_path):
    with pytest.raises(ValueError, match="width"):
        load_dashboards(_write(tmp_path, _doc(_chart(width=13))), set(DATASETS))


def test_chart_without_metric_rejected(tmp_path):
    with pytest.raises(ValueError, match="metrics"):
        load_dashboards(_write(tmp_path, _doc(_chart(metrics=[]))), set(DATASETS))


def _spec(**over) -> ChartSpec:
    (d,) = load_dashboards_from_doc(_doc(_chart(**over)))
    return d.charts[0]


def load_dashboards_from_doc(doc: dict) -> list[DashboardSpec]:
    import tempfile

    with tempfile.TemporaryDirectory() as t:
        return load_dashboards(_write(Path(t), doc), set(DATASETS))


def test_timeseries_params_use_dataset_time_column_and_adhoc_metric():
    spec = _spec(groupby=["current_symbol"], time_grain="P1W", where=["current_symbol IN ('AAPL')"])
    p = chart_params(spec, datasource_id=7, main_dttm_col="trade_date")
    assert p["viz_type"] == "echarts_timeseries_line"
    assert p["datasource"] == "7__table"
    assert p["x_axis"] == "trade_date"
    assert p["time_grain_sqla"] == "P1W"
    assert p["groupby"] == ["current_symbol"]
    (m,) = p["metrics"]
    assert m["expressionType"] == "SQL" and m["sqlExpression"] == "MAX(raw_close)" and m["label"] == "Giá"
    clauses = {f["expressionType"]: f for f in p["adhoc_filters"]}
    assert clauses["SQL"]["sqlExpression"] == "current_symbol IN ('AAPL')"
    assert clauses["SQL"]["clause"] == "WHERE"
    temporal = clauses["SIMPLE"]
    assert temporal["operator"] == "TEMPORAL_RANGE"
    assert temporal["subject"] == "trade_date"
    assert temporal["comparator"] == "No filter"


def test_saved_metric_passes_through_by_name():
    spec = _spec(metrics=["total_market_cap"])
    p = chart_params(spec, datasource_id=1, main_dttm_col="trade_date")
    assert p["metrics"] == ["total_market_cap"]


def test_time_range_override():
    spec = _spec(time_range="Last year")
    p = chart_params(spec, datasource_id=1, main_dttm_col="trade_date")
    temporal = [f for f in p["adhoc_filters"] if f.get("operator") == "TEMPORAL_RANGE"][0]
    assert temporal["comparator"] == "Last year"


def test_table_params_have_no_x_axis():
    spec = _spec(viz_type="table", groupby=["current_symbol"])
    p = chart_params(spec, datasource_id=1, main_dttm_col="trade_date")
    assert p["viz_type"] == "table"
    assert p["query_mode"] == "aggregate"
    assert "x_axis" not in p and "time_grain_sqla" not in p
    assert p["groupby"] == ["current_symbol"]


def test_extra_is_merged_last():
    spec = _spec(extra={"stack": "Stack", "row_limit": 5})
    p = chart_params(spec, datasource_id=1, main_dttm_col="trade_date")
    assert p["stack"] == "Stack" and p["row_limit"] == 5


def test_params_are_json_serialisable():
    spec = _spec(groupby=["current_symbol"])
    json.dumps(chart_params(spec, datasource_id=1, main_dttm_col="trade_date"))


def test_layout_contains_every_chart_and_rows_fit_12_columns():
    doc = _doc(
        _chart(name="a", width=12),
        _chart(name="b", width=6),
        _chart(name="c", width=6),
        _chart(name="d", width=4),
    )
    (dash,) = load_dashboards_from_doc(doc)
    layout = dashboard_layout(dash, {"a": 10, "b": 11, "c": 12, "d": 13})
    charts = [v for v in layout.values() if isinstance(v, dict) and v.get("type") == "CHART"]
    assert sorted(c["meta"]["chartId"] for c in charts) == [10, 11, 12, 13]
    rows = [v for v in layout.values() if isinstance(v, dict) and v.get("type") == "ROW"]
    assert len(rows) == 3
    for r in rows:
        assert sum(layout[c]["meta"]["width"] for c in r["children"]) <= 12
    assert layout["ROOT_ID"]["children"] == ["GRID_ID"]
    assert layout["GRID_ID"]["children"] == [r["id"] for r in rows]
    json.dumps(layout)


def test_layout_parent_chain_is_consistent():
    (dash,) = load_dashboards_from_doc(_doc(_chart(name="a", width=6), _chart(name="b", width=6)))
    layout = dashboard_layout(dash, {"a": 1, "b": 2})
    for key, node in layout.items():
        if not isinstance(node, dict) or "children" not in node:
            continue
        for child in node["children"]:
            assert child in layout, f"{key} trỏ tới {child} không tồn tại"
