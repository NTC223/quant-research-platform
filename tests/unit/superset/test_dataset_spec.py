from __future__ import annotations

import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
BOOTSTRAP_DIR = REPO / "k8s" / "charts" / "superset" / "bootstrap"

sys.path.insert(0, str(BOOTSTRAP_DIR))

import bootstrap  # noqa: E402
from dataset_spec import DatasetSpec, Metric, load_specs, plan_changes  # noqa: E402

EXPECTED_NAMES = [
    "ds_valuation_metric",
    "ds_valuation_sector",
    "ds_daily_price",
    "ds_alpaca_daily_bar",
    "ds_price_vendor_compare",
    "ds_income_statement_quarterly",
    "ds_income_statement_annual",
    "ds_balance_sheet_quarterly",
    "ds_balance_sheet_annual",
    "ds_cash_flow_quarterly",
    "ds_cash_flow_annual",
    "ds_vendor_financial_metric_quarterly",
    "ds_vendor_financial_metric_annual",
    "ds_cash_dividend",
    "ds_stock_split",
    "ds_share_count",
    "ds_ipo_event",
    "ds_delisting",
    "ds_merger_acquisition",
    "ds_spinoff",
    "ds_symbol_change",
    "ds_institutional_holding_summary",
    "ds_insider_transaction",
    "ds_macro_observation",
    "ds_index_membership",
    "ds_earnings_announcement",
    "ds_material_event",
]


@pytest.fixture(scope="module")
def specs() -> list[DatasetSpec]:
    return load_specs(BOOTSTRAP_DIR)


def test_27_datasets_names(specs):
    assert [s.name for s in specs] == EXPECTED_NAMES


def test_no_semicolon_and_fact_is_current(specs):
    for s in specs:
        assert ";" not in s.sql, s.name
        assert "is_current = true" in s.sql, s.name
        assert "is_current" in s.reference_count_sql, s.name


def _select_list(sql: str) -> list[str]:
    body = sql.split("SELECT", 1)[1].split("\nFROM ", 1)[0]
    names = []
    for item in body.split(","):
        item = item.strip()
        alias = re.search(r"\bAS\s+(\w+)$", item, re.I)
        names.append(alias.group(1) if alias else item.split(".")[-1])
    return names


def test_main_dttm_col_selected(specs):
    for s in specs:
        assert s.main_dttm_col in _select_list(s.sql), s.name


def test_main_dttm_col_values(specs):
    by_name = {s.name: s.main_dttm_col for s in specs}
    assert {n for n, c in by_name.items() if c == "trade_date"} == {
        "ds_valuation_metric",
        "ds_valuation_sector",
        "ds_daily_price",
        "ds_alpaca_daily_bar",
        "ds_price_vendor_compare",
    }
    reports = {n for n in EXPECTED_NAMES if n.endswith(("_quarterly", "_annual"))}
    assert len(reports) == 8
    assert {n for n, c in by_name.items() if c == "calendar_date"} == reports
    assert by_name["ds_share_count"] == "observation_date"
    assert by_name["ds_macro_observation"] == "observation_date"
    assert by_name["ds_insider_transaction"] == "transaction_date"
    assert by_name["ds_earnings_announcement"] == "filing_date"
    assert by_name["ds_material_event"] == "filing_date"


def test_metrics_declared(specs):
    declared = {(s.name, m.expression) for s in specs for m in s.metrics}
    assert len(declared) == 7
    names = [m.name for s in specs for m in s.metrics]
    assert len(names) == len(set(names))
    assert "count" not in names
    for s in specs:
        for m in s.metrics:
            assert m.verbose_name, (s.name, m.name)


def test_reference_period_filter(specs):
    for s in specs:
        if s.name.endswith("_quarterly"):
            assert "period <> 'FY'" in s.reference_count_sql, s.name
        elif s.name.endswith("_annual"):
            assert "period = 'FY'" in s.reference_count_sql, s.name
        else:
            assert "period" not in s.reference_count_sql, s.name


def test_reference_counts_the_dataset_fact(specs):
    for s in specs:
        fact = re.search(r"^FROM (curated\.\w+) ", s.sql, re.M).group(1)
        assert f"FROM {fact}" in s.reference_count_sql, s.name
        assert s.reference_count_sql.startswith("SELECT count(*) FROM "), s.name


def test_reference_exceptions(specs):
    by_name = {s.name: s for s in specs}
    assert by_name["ds_valuation_sector"].reference_count_sql == (
        "SELECT count(*) FROM curated.curated_fact_valuation_metric f "
        "JOIN curated.curated_dim_security s ON s.security_id = f.security_id "
        "WHERE f.is_current AND s.is_primary_class"
    )
    cmp_ref = by_name["ds_price_vendor_compare"].reference_count_sql
    assert "curated.curated_fact_alpaca_daily_bar" in cmp_ref
    assert "a.security_id = p.security_id" in cmp_ref and "a.trade_date = p.trade_date" in cmp_ref
    assert "p.is_current" in cmp_ref and "a.is_current" in cmp_ref
    assert by_name["ds_daily_price"].reference_count_sql == (
        "SELECT count(*) FROM curated.curated_fact_daily_price WHERE is_current"
    )


def _as_existing(s: DatasetSpec) -> dict:
    return {
        "description": s.description,
        "sql": s.sql,
        "main_dttm_col": s.main_dttm_col,
        "metrics": {m.name: {"expression": m.expression, "verbose_name": m.verbose_name} for m in s.metrics},
    }


def test_plan_is_idempotent_by_name(specs):
    existing = {s.name: _as_existing(s) for s in specs}
    plan = plan_changes(specs, existing)
    assert plan == [("keep", s.name) for s in specs]

    existing["ds_editor_own"] = {"description": "", "sql": "SELECT 1", "main_dttm_col": None, "metrics": {}}
    existing["ds_daily_price"]["metrics"]["count"] = {"expression": "COUNT(*)", "verbose_name": "COUNT(*)"}
    plan = plan_changes(specs, existing)
    assert plan == [("keep", s.name) for s in specs]
    assert all(name != "ds_editor_own" for _, name in plan)

    del existing["ds_spinoff"]
    existing["ds_delisting"]["sql"] = "SELECT 2"
    existing["ds_ipo_event"]["main_dttm_col"] = "known_from"
    existing["ds_valuation_sector"]["metrics"]["total_market_cap"]["expression"] = "SUM(1)"
    del existing["ds_merger_acquisition"]["metrics"][specs[EXPECTED_NAMES.index("ds_merger_acquisition")].metrics[0].name]
    plan = dict((n, a) for a, n in plan_changes(specs, existing))
    assert plan["ds_spinoff"] == "create"
    assert plan["ds_delisting"] == "update"
    assert plan["ds_ipo_event"] == "update"
    assert plan["ds_valuation_sector"] == "update"
    assert plan["ds_merger_acquisition"] == "update"
    assert plan["ds_daily_price"] == "keep"
    assert set(plan.values()) <= {"create", "update", "keep"}
    assert len(plan) == 27


def test_load_specs_rejects_orphan_sql(tmp_path):
    (tmp_path / "datasets").mkdir()
    (tmp_path / "datasets.yaml").write_text(
        "datasets:\n"
        "  - name: ds_a\n"
        "    description: a\n"
        "    main_dttm_col: d\n"
        "    fact: curated.t\n",
        encoding="utf-8",
    )
    (tmp_path / "datasets" / "ds_a.sql").write_text("SELECT d FROM curated.t WHERE is_current = true\n")
    assert [s.name for s in load_specs(tmp_path)] == ["ds_a"]

    (tmp_path / "datasets" / "ds_orphan.sql").write_text("SELECT 1\n")
    with pytest.raises(ValueError, match="ds_orphan"):
        load_specs(tmp_path)


def test_load_specs_rejects_missing_sql_and_semicolon(tmp_path):
    (tmp_path / "datasets").mkdir()
    (tmp_path / "datasets.yaml").write_text(
        "datasets:\n  - name: ds_a\n    description: a\n    main_dttm_col: d\n    fact: curated.t\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ds_a"):
        load_specs(tmp_path)
    (tmp_path / "datasets" / "ds_a.sql").write_text("SELECT d FROM curated.t WHERE is_current = true;\n")
    with pytest.raises(ValueError, match=";"):
        load_specs(tmp_path)


def test_specs_are_frozen(specs):
    with pytest.raises(Exception):
        specs[0].name = "x"  # type: ignore[misc]
    m = Metric(name="a", expression="SUM(x)", verbose_name="A")
    assert replace(m, name="b").name == "b"


class _DeadEngine:
    def connect(self):
        raise ConnectionError("connection refused")


def test_wait_for_trino_times_out(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(bootstrap.time, "sleep", lambda s: sleeps.append(s))
    with pytest.raises(RuntimeError, match="wake-trino"):
        bootstrap.wait_for_trino(_DeadEngine(), timeout_s=0)
    assert sum(sleeps) <= 0


def test_wait_for_trino_retries_then_succeeds(monkeypatch):
    calls = {"n": 0}

    class _Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def exec_driver_sql(self, sql):
            assert sql == "SELECT 1"

    class _FlakyEngine:
        def connect(self):
            calls["n"] += 1
            if calls["n"] < 3:
                raise ConnectionError("starting")
            return _Conn()

    monkeypatch.setattr(bootstrap.time, "sleep", lambda s: None)
    bootstrap.wait_for_trino(_FlakyEngine(), timeout_s=300)
    assert calls["n"] == 3


def test_database_uri_host_is_trino_service_not_deployment():
    from urllib.parse import urlsplit

    from lakehouse_power.components import TRINO_BASE_URL

    assert urlsplit(bootstrap.DATABASE_URI).hostname == urlsplit(TRINO_BASE_URL).hostname
    assert urlsplit(bootstrap.DATABASE_URI).hostname == "alpha-data-trino.data.svc.cluster.local"
