from __future__ import annotations

from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any

import pytest
from zoneinfo import ZoneInfo

from common.publication_calendar import ET_ZONE, SessionCalendar
from pipelines.modeling.readiness import (
    DEFAULT_CALENDAR_SEED_PATH,
    DEFAULT_MACRO_SEED_PATH,
    DEFAULT_SOURCES_PATH,
    PublicationRule,
    endpoint_ready_through,
    family_endpoints,
    family_ready_through,
    load_rules,
    next_pub,
    pub_of,
    read_endpoint_inputs,
    ready_by_data,
    ready_by_time,
)


@pytest.fixture
def session_calendar() -> SessionCalendar:
    return SessionCalendar.from_seed(DEFAULT_CALENDAR_SEED_PATH)


@pytest.fixture
def real_rules() -> dict[str, PublicationRule]:
    return load_rules(DEFAULT_SOURCES_PATH, DEFAULT_MACRO_SEED_PATH)


def test_load_rules_structure(real_rules):
    assert "sharadar.stocks" in real_rules
    assert real_rules["sharadar.stocks"].cadence == "per_session"
    assert real_rules["sharadar.stocks"].day_offset == 0
    assert real_rules["sharadar.stocks"].time_et == time(17, 30)
    assert real_rules["sharadar.stocks"].calendar == "NYSE"

    assert "sharadar.daily" in real_rules
    assert real_rules["sharadar.daily"].cadence == "per_session"

    assert "alpaca.daily_bars" in real_rules
    assert real_rules["alpaca.daily_bars"].cadence == "per_session"
    assert real_rules["alpaca.daily_bars"].day_offset == 1
    assert real_rules["alpaca.daily_bars"].time_et == time(0, 15)

    assert real_rules["sharadar.insiders"].cadence == "sparse"
    assert real_rules["sharadar.fundamentals"].cadence == "sparse"
    assert real_rules["sharadar.tickers"].cadence == "sparse"
    assert real_rules["sharadar.actions"].cadence == "sparse"
    assert real_rules["sharadar.events"].cadence == "sparse"
    assert real_rules["sharadar.sp500"].cadence == "sparse"
    assert real_rules["sharadar.holdings_ticker"].cadence == "sparse"

    assert "fred.SOFR" in real_rules
    assert real_rules["fred.SOFR"].cadence == "per_session"
    assert real_rules["fred.SOFR"].calendar == "SIFMA"
    assert real_rules["fred.SOFR"].day_offset == 1
    assert real_rules["fred.SOFR"].time_et == time(8, 0)

    assert "fred.VIXCLS" in real_rules
    assert real_rules["fred.VIXCLS"].calendar == "NYSE"
    assert real_rules["fred.VIXCLS"].day_offset == 1
    assert real_rules["fred.VIXCLS"].time_et == time(9, 37)

    assert "fred.DGS10" in real_rules
    assert real_rules["fred.DGS10"].calendar == "FED"
    assert real_rules["fred.DGS10"].day_offset == 1
    assert real_rules["fred.DGS10"].time_et == time(16, 15)

    assert "fred.SP500" in real_rules
    assert real_rules["fred.SP500"].calendar == "NYSE"
    assert real_rules["fred.SP500"].day_offset == 0
    assert real_rules["fred.SP500"].time_et == time(20, 3)

    assert "fred.ICSA" not in real_rules
    assert "fred.DTWEXBGS" not in real_rules
    assert "fred.CPIAUCSL" not in real_rules
    assert "fred.GDP" not in real_rules


def test_spec_33_sep_pulled_1745_d(session_calendar, real_rules):
    d = date(2026, 10, 14)
    rule = real_rules["sharadar.stocks"]
    pulled_at = datetime(2026, 10, 14, 17, 45, tzinfo=ET_ZONE)

    np = next_pub(rule, pulled_at, session_calendar)
    assert np == datetime(2026, 10, 15, 17, 30, tzinfo=ET_ZONE)

    rt = ready_by_time(rule, pulled_at, session_calendar)
    assert rt == d


def test_spec_33_sep_pulled_1600_d(session_calendar, real_rules):
    d = date(2026, 10, 14)
    rule = real_rules["sharadar.stocks"]
    pulled_at = datetime(2026, 10, 14, 16, 0, tzinfo=ET_ZONE)

    np = next_pub(rule, pulled_at, session_calendar)
    assert np == datetime(2026, 10, 14, 17, 30, tzinfo=ET_ZONE)

    rt = ready_by_time(rule, pulled_at, session_calendar)
    assert rt == date(2026, 10, 13)


def test_spec_33_insiders_pulled_0215_d_plus_1(session_calendar, real_rules):
    d = date(2026, 10, 14)
    rule = real_rules["sharadar.insiders"]
    pulled_at = datetime(2026, 10, 15, 2, 15, tzinfo=ET_ZONE)

    np = next_pub(rule, pulled_at, session_calendar)
    assert np == datetime(2026, 10, 16, 2, 0, tzinfo=ET_ZONE)

    rt = ready_by_time(rule, pulled_at, session_calendar)
    assert rt == d


def test_spec_33_sofr_pulled_0815_d_plus_1(session_calendar, real_rules):
    d = date(2026, 10, 14)
    rule = real_rules["fred.SOFR"]
    pulled_at = datetime(2026, 10, 15, 8, 15, tzinfo=ET_ZONE)

    np = next_pub(rule, pulled_at, session_calendar)
    assert np == datetime(2026, 10, 16, 8, 0, tzinfo=ET_ZONE)

    rt = ready_by_time(rule, pulled_at, session_calendar)
    assert rt == d


def test_spec_33_vix_pulled_0030_d_plus_1(session_calendar, real_rules):
    d = date(2026, 10, 14)
    rule = real_rules["fred.VIXCLS"]
    pulled_at = datetime(2026, 10, 15, 0, 30, tzinfo=ET_ZONE)

    np = next_pub(rule, pulled_at, session_calendar)
    assert np == datetime(2026, 10, 15, 9, 37, tzinfo=ET_ZONE)

    rt = ready_by_time(rule, pulled_at, session_calendar)
    assert rt == d


def test_spec_33_sep_data_b_equals_d(session_calendar, real_rules):
    d = date(2026, 10, 14)
    rule = real_rules["sharadar.stocks"]
    rd = ready_by_data(rule, d, session_calendar)
    assert rd == d


def test_spec_33_sep_data_missing_d(session_calendar, real_rules):
    d = date(2026, 10, 14)
    b = date(2026, 10, 13)
    rule = real_rules["sharadar.stocks"]
    rd = ready_by_data(rule, b, session_calendar)
    assert rd == b


def test_spec_33_vix_data_at_0845_d_plus_1_b_equals_d_minus_1(session_calendar, real_rules):
    d = date(2026, 10, 14)
    b = date(2026, 10, 13)
    rule = real_rules["fred.VIXCLS"]
    pulled_at = datetime(2026, 10, 15, 8, 45, tzinfo=ET_ZONE)

    rt = ready_by_time(rule, pulled_at, session_calendar)
    assert rt == d

    rd = ready_by_data(rule, b, session_calendar)
    assert rd == d

    ready = endpoint_ready_through(rule, pulled_at, b, session_calendar)
    assert ready == d


def test_columbus_day_2024_dgs10_not_stuck(session_calendar, real_rules):
    rule = real_rules["fred.DGS10"]
    b = date(2024, 10, 11)
    columbus_day = date(2024, 10, 14)

    rd = ready_by_data(rule, b, session_calendar)
    assert rd == date(2024, 10, 15)
    assert rd >= columbus_day

    pulled_at = datetime(2024, 10, 14, 16, 30, tzinfo=ET_ZONE)
    ready = endpoint_ready_through(rule, pulled_at, b, session_calendar)
    assert ready == columbus_day


def test_good_friday_2026_04_03(session_calendar, real_rules):
    rule = real_rules["sharadar.stocks"]
    thursday = date(2026, 4, 2)
    good_friday = date(2026, 4, 3)

    rd = ready_by_data(rule, thursday, session_calendar)
    assert rd == thursday

    pulled_at = datetime(2026, 4, 3, 17, 45, tzinfo=ET_ZONE)
    ready = endpoint_ready_through(rule, pulled_at, thursday, session_calendar)
    assert ready == thursday


def test_saturday_run_insiders_and_alpaca(session_calendar, real_rules):
    friday = date(2026, 10, 16)
    insiders_rule = real_rules["sharadar.insiders"]
    alpaca_rule = real_rules["alpaca.daily_bars"]

    pulled_sat_0215 = datetime(2026, 10, 17, 2, 15, tzinfo=ET_ZONE)
    insiders_ready = endpoint_ready_through(insiders_rule, pulled_sat_0215, None, session_calendar)
    assert insiders_ready == friday

    pulled_sat_0100 = datetime(2026, 10, 17, 1, 0, tzinfo=ET_ZONE)
    insiders_not_ready = endpoint_ready_through(insiders_rule, pulled_sat_0100, None, session_calendar)
    assert insiders_not_ready == date(2026, 10, 15)

    pulled_sat_0030 = datetime(2026, 10, 17, 0, 30, tzinfo=ET_ZONE)
    alpaca_ready = endpoint_ready_through(alpaca_rule, pulled_sat_0030, friday, session_calendar)
    assert alpaca_ready == friday


def test_family_endpoints_miniature_manifest(real_rules):
    mini_manifest = {
        "nodes": {
            "model.analytics.std_tx_daily_price_bar": {
                "name": "std_tx_daily_price_bar",
                "depends_on": {"nodes": ["source.analytics.raw.raw_sharadar_stocks"]},
            },
            "model.analytics.std_cm_trading_day": {
                "name": "std_cm_trading_day",
                "depends_on": {"nodes": ["model.analytics.std_tx_daily_price_bar"]},
            },
            "model.analytics.curated_dim_date": {
                "name": "curated_dim_date",
                "depends_on": {"nodes": ["model.analytics.std_cm_trading_day"]},
            },
            "model.analytics.std_ac_valuation_metric": {
                "name": "std_ac_valuation_metric",
                "depends_on": {"nodes": ["source.analytics.raw.raw_sharadar_daily"]},
            },
            "model.analytics.curated_universe_membership": {
                "name": "curated_universe_membership",
                "depends_on": {
                    "nodes": [
                        "model.analytics.std_ac_valuation_metric",
                        "source.analytics.raw.raw_sharadar_sp500",
                        "model.analytics.curated_dim_date",
                    ]
                },
            },
            "model.analytics.__spine_daily": {
                "name": "__spine_daily",
                "depends_on": {"nodes": ["model.analytics.curated_universe_membership"]},
            },
            "model.analytics.curated_fields_price_daily": {
                "name": "curated_fields_price_daily",
                "depends_on": {
                    "nodes": [
                        "model.analytics.__spine_daily",
                        "model.analytics.std_tx_daily_price_bar",
                    ]
                },
            },
            "model.analytics.curated_fields_vwap_daily": {
                "name": "curated_fields_vwap_daily",
                "depends_on": {
                    "nodes": [
                        "model.analytics.__spine_daily",
                        "source.analytics.raw.raw_alpaca_daily_bars",
                    ]
                },
            },
            "model.analytics.curated_macro_daily": {
                "name": "curated_macro_daily",
                "depends_on": {
                    "nodes": [
                        "model.analytics.curated_dim_date",
                        "source.analytics.raw.raw_fred_series_observations",
                    ]
                },
            },
        },
        "sources": {
            "source.analytics.raw.raw_sharadar_stocks": {"name": "raw_sharadar_stocks"},
            "source.analytics.raw.raw_sharadar_daily": {"name": "raw_sharadar_daily"},
            "source.analytics.raw.raw_sharadar_sp500": {"name": "raw_sharadar_sp500"},
            "source.analytics.raw.raw_alpaca_daily_bars": {"name": "raw_alpaca_daily_bars"},
            "source.analytics.raw.raw_fred_series_observations": {"name": "raw_fred_series_observations"},
        },
    }

    fam_map = family_endpoints(mini_manifest, rules=real_rules)

    assert "sharadar.daily" in fam_map["curated_fields_price_daily"]
    assert "sharadar.sp500" in fam_map["curated_fields_price_daily"]
    assert "sharadar.stocks" in fam_map["curated_fields_price_daily"]

    assert "sharadar.daily" in fam_map["curated_fields_vwap_daily"]
    assert "sharadar.sp500" in fam_map["curated_fields_vwap_daily"]
    assert "alpaca.daily_bars" in fam_map["curated_fields_vwap_daily"]

    assert "sharadar.stocks" in fam_map["curated_macro_daily"]

    assert "fred.SOFR" in fam_map["curated_macro_daily"]
    assert "fred.DFF" in fam_map["curated_macro_daily"]
    assert "fred.VIXCLS" in fam_map["curated_macro_daily"]
    assert "fred.ICSA" not in fam_map["curated_macro_daily"]


def test_family_ready_through():
    endpoints = {
        "mart_equity": frozenset({"sharadar.stocks", "sharadar.daily", "sharadar.sp500"}),
        "mart_macro": frozenset({"sharadar.stocks", "fred.SOFR"}),
    }
    ep_ready = {
        "sharadar.stocks": date(2026, 10, 14),
        "sharadar.daily": date(2026, 10, 13),
        "sharadar.sp500": date(2026, 10, 14),
        "fred.SOFR": date(2026, 10, 14),
    }

    res = family_ready_through(endpoints, ep_ready)
    assert res["mart_equity"] == date(2026, 10, 13)
    assert res["mart_macro"] == date(2026, 10, 14)


def test_family_ready_through_missing_endpoint_excluded():
    endpoints = {
        "mart_equity": frozenset({"sharadar.stocks", "sharadar.daily", "sharadar.sp500"}),
        "mart_macro": frozenset({"sharadar.stocks", "fred.SOFR"}),
    }
    ep_ready = {
        "sharadar.stocks": date(2026, 10, 14),
        "sharadar.sp500": date(2026, 10, 14),
        "fred.SOFR": date(2026, 10, 14),
    }

    res = family_ready_through(endpoints, ep_ready)
    assert "mart_equity" not in res
    assert res["mart_macro"] == date(2026, 10, 14)

    rule_stocks = PublicationRule(calendar="NYSE", day_offset=0, time_et=time(17, 45), cadence="per_session")
    rules = {"sharadar.stocks": rule_stocks}
    endpoints_unruled = {
        "mart_with_unruled": frozenset({"sharadar.stocks", "unknown.endpoint"}),
    }
    res_unruled = family_ready_through(
        endpoints_unruled,
        {"sharadar.stocks": date(2026, 10, 14)},
        rules=rules,
    )
    assert res_unruled["mart_with_unruled"] == date(2026, 10, 14)


class _MockTable:
    def __init__(self, rows: list[dict[str, Any]]):
        self._rows = rows

    def scan(self, selected_fields=None, row_filter=None):
        return self

    def to_arrow(self):
        class _ArrowTable:
            def __init__(self, rows):
                self._rows = rows

            def to_pylist(self):
                return self._rows

        return _ArrowTable(self._rows)


class _MockCatalog:
    def __init__(self, tables: dict[str, list[dict[str, Any]]]):
        self._tables = {k: _MockTable(v) for k, v in tables.items()}

    def load_table(self, identifier: str):
        if identifier in self._tables:
            return self._tables[identifier]
        short = identifier.split(".")[-1]
        if short in self._tables:
            return self._tables[short]
        raise KeyError(f"Table not found: {identifier}")


def test_read_endpoint_inputs_with_mock_catalog():
    rules = {
        "sharadar.stocks": PublicationRule("NYSE", 0, time(17, 30), "per_session"),
        "sharadar.insiders": PublicationRule("NYSE", 1, time(2, 0), "sparse"),
        "fred.SOFR": PublicationRule("SIFMA", 1, time(8, 0), "per_session"),
    }

    mock_load_log = [
        {"source": "sharadar", "endpoint": "stocks", "pulled_at": "2026-10-13T17:45:00+00:00", "scope_keys": None},
        {"source": "sharadar", "endpoint": "stocks", "pulled_at": "2026-10-14T17:45:00+00:00", "scope_keys": None},
        {"source": "sharadar", "endpoint": "insiders", "pulled_at": "2026-10-15T02:15:00+00:00", "scope_keys": None},
        {"source": "fred", "endpoint": "series_observations", "pulled_at": "2026-10-15T08:15:00+00:00", "scope_keys": "SOFR,DFF"},
        {"source": "fred", "endpoint": "series_observations", "pulled_at": "2026-10-15T09:00:00+00:00", "scope_keys": "VIXCLS"},
    ]

    mock_stocks_data = [
        {"date": "2026-10-13"},
        {"date": "2026-10-14"},
    ]

    mock_fred_data = [
        {"series_id": "SOFR", "date": "2026-10-13", "value": "4.85"},
        {"series_id": "SOFR", "date": "2026-10-14", "value": "4.86"},
        {"series_id": "SOFR", "date": "2026-10-15", "value": "."},
        {"series_id": "DFF", "date": "2026-10-15", "value": "4.83"},
    ]

    cat = _MockCatalog({
        "raw.raw_load_log": mock_load_log,
        "raw.raw_sharadar_stocks": mock_stocks_data,
        "raw.raw_fred_series_observations": mock_fred_data,
    })

    inputs = read_endpoint_inputs(cat, rules)

    pulled, max_b = inputs["sharadar.stocks"]
    assert pulled == datetime(2026, 10, 14, 17, 45, tzinfo=timezone.utc)
    assert max_b == date(2026, 10, 14)

    pulled_insiders, max_b_insiders = inputs["sharadar.insiders"]
    assert pulled_insiders == datetime(2026, 10, 15, 2, 15, tzinfo=timezone.utc)
    assert max_b_insiders is None

    pulled_sofr, max_b_sofr = inputs["fred.SOFR"]
    assert pulled_sofr == datetime(2026, 10, 15, 8, 15, tzinfo=timezone.utc)
    assert max_b_sofr == date(2026, 10, 14)


def test_sp500_sparse_does_not_block_on_late_data(session_calendar, real_rules):
    rule = real_rules["fred.SP500"]
    assert rule.cadence == "sparse"
    assert real_rules["fred.VIXCLS"].cadence == "per_session"
    pulled_at = datetime(2026, 11, 3, 11, 0, tzinfo=ET_ZONE)
    rt = endpoint_ready_through(rule, pulled_at, date(2026, 10, 30), session_calendar)
    assert rt == ready_by_time(rule, pulled_at, session_calendar)
    assert rt > date(2026, 10, 30)
