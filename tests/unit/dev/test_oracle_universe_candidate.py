from __future__ import annotations

import datetime as dt
import hashlib
import polars as pl
import pytest

from scripts.dev.oracle_universe_candidate import (
    candidate_intervals,
    compare_candidate_intervals,
    _scan_raw_tickers,
)


def _sharadar_security_id(permaticker: int) -> str:
    h = hashlib.sha256(f"sharadar:permaticker:{permaticker}".encode("utf-8")).hexdigest()
    return "S" + h[:15].upper()


def test_adr_excluded_when_not_in_categories() -> None:
    df = pl.DataFrame({
        "permaticker": [101, 102],
        "source_table": ["SEP", "SEP"],
        "category": ["ADR Common Stock", "Domestic Common Stock"],
        "siccode": [3559, 3559],
        "valid_from_run": [dt.date(2026, 10, 14), dt.date(2026, 10, 14)],
        "valid_to_run": [None, None],
        "lastpricedate": [dt.date(2026, 10, 26), dt.date(2026, 10, 26)],
    })

    res = candidate_intervals(
        df,
        categories=["Domestic Common Stock"],
        excluded_siccodes=[6770],
        window_years=10,
    )

    expected_sid = _sharadar_security_id(102)
    assert len(res) == 1
    assert res["security_id"][0] == expected_sid
    assert res["candidate_from"][0] == dt.date(1900, 1, 1)
    assert res["candidate_to"][0] == dt.date(2036, 10, 27)


def test_sic_6770_excluded() -> None:
    df = pl.DataFrame({
        "permaticker": [201, 202, 203],
        "source_table": ["SEP", "SEP", "SEP"],
        "category": ["Domestic Common Stock", "Domestic Common Stock", "Domestic Common Stock"],
        "siccode": [6770, None, 3559],
        "valid_from_run": [dt.date(2026, 10, 14), dt.date(2026, 10, 14), dt.date(2026, 10, 14)],
        "valid_to_run": [None, None, None],
        "lastpricedate": [dt.date(2026, 10, 26), dt.date(2026, 10, 26), dt.date(2026, 10, 26)],
    })

    res = candidate_intervals(
        df,
        categories=["Domestic Common Stock"],
        excluded_siccodes=[6770],
        window_years=10,
    )

    sid_null = _sharadar_security_id(202)
    sid_3559 = _sharadar_security_id(203)
    sids = set(res["security_id"].to_list())

    assert len(res) == 2
    assert _sharadar_security_id(201) not in sids
    assert sid_null in sids
    assert sid_3559 in sids


def test_sic_change_creates_interval_from_change_date() -> None:
    df = pl.DataFrame({
        "permaticker": [10001, 10001],
        "source_table": ["SEP", "SEP"],
        "category": ["Domestic Common Stock", "Domestic Common Stock"],
        "siccode": [6770, 3559],
        "valid_from_run": [dt.date(2026, 10, 14), dt.date(2026, 10, 27)],
        "valid_to_run": [dt.date(2026, 10, 27), None],
        "lastpricedate": [dt.date(2026, 10, 26), dt.date(2026, 10, 26)],
    })

    res = candidate_intervals(
        df,
        categories=["Domestic Common Stock"],
        excluded_siccodes=[6770],
        window_years=10,
    )

    assert len(res) == 1
    row = res.to_dicts()[0]
    assert row["security_id"] == "S2E926E658E81B5E"
    assert row["candidate_from"] == dt.date(2026, 10, 27)
    assert row["candidate_to"] == dt.date(2036, 10, 27)


def test_overlapping_intervals_merged() -> None:
    df = pl.DataFrame({
        "permaticker": [30001, 30001],
        "source_table": ["SEP", "SEP"],
        "category": ["Domestic Common Stock", "Domestic Common Stock"],
        "siccode": [3559, 3559],
        "valid_from_run": [dt.date(2026, 10, 14), dt.date(2026, 10, 20)],
        "valid_to_run": [dt.date(2026, 10, 25), None],
        "lastpricedate": [dt.date(2026, 10, 14), dt.date(2026, 10, 26)],
    })

    res = candidate_intervals(
        df,
        categories=["Domestic Common Stock"],
        excluded_siccodes=[6770],
        window_years=10,
    )

    assert len(res) == 1
    row = res.to_dicts()[0]
    assert row["security_id"] == _sharadar_security_id(30001)
    assert row["candidate_from"] == dt.date(1900, 1, 1)
    assert row["candidate_to"] == dt.date(2036, 10, 27)


def test_contiguous_intervals_merged() -> None:
    df = pl.DataFrame({
        "permaticker": [30002, 30002],
        "source_table": ["SEP", "SEP"],
        "category": ["Domestic Common Stock", "Domestic Common Stock"],
        "siccode": [3559, 3559],
        "valid_from_run": [dt.date(2026, 10, 14), dt.date(2026, 10, 20)],
        "valid_to_run": [dt.date(2026, 10, 20), None],
        "lastpricedate": [dt.date(2026, 10, 14), dt.date(2026, 10, 26)],
    })

    res = candidate_intervals(
        df,
        categories=["Domestic Common Stock"],
        excluded_siccodes=[6770],
        window_years=10,
    )

    assert len(res) == 1
    row = res.to_dicts()[0]
    assert row["security_id"] == _sharadar_security_id(30002)
    assert row["candidate_from"] == dt.date(1900, 1, 1)
    assert row["candidate_to"] == dt.date(2036, 10, 27)


def test_non_sep_source_table_excluded() -> None:
    df = pl.DataFrame({
        "permaticker": [40001],
        "source_table": ["SF1"],
        "category": ["Domestic Common Stock"],
        "siccode": [3559],
        "valid_from_run": [dt.date(2026, 10, 14)],
        "valid_to_run": [None],
        "lastpricedate": [dt.date(2026, 10, 26)],
    })

    res = candidate_intervals(df)
    assert len(res) == 0


def test_exit_and_reenter_keeps_separate_intervals() -> None:
    df = pl.DataFrame({
        "permaticker": [50001, 50001, 50001],
        "source_table": ["SEP", "SEP", "SEP"],
        "category": ["Domestic Common Stock", "Domestic Common Stock", "Domestic Common Stock"],
        "siccode": [3559, 6770, 3559],
        "valid_from_run": [dt.date(2026, 10, 14), dt.date(2026, 10, 20), dt.date(2026, 10, 27)],
        "valid_to_run": [dt.date(2026, 10, 20), dt.date(2026, 10, 27), None],
        "lastpricedate": [dt.date(2026, 10, 26), dt.date(2026, 10, 26), dt.date(2026, 10, 26)],
    })

    res = candidate_intervals(
        df,
        categories=["Domestic Common Stock"],
        excluded_siccodes=[6770],
        window_years=10,
    )

    assert len(res) == 2
    rows = res.to_dicts()
    assert rows[0]["candidate_from"] == dt.date(1900, 1, 1)
    assert rows[0]["candidate_to"] == dt.date(2026, 10, 20)
    assert rows[1]["candidate_from"] == dt.date(2026, 10, 27)
    assert rows[1]["candidate_to"] == dt.date(2036, 10, 27)


def test_null_lastpricedate_excluded() -> None:
    df = pl.DataFrame({
        "permaticker": [60001],
        "source_table": ["SEP"],
        "category": ["Domestic Common Stock"],
        "siccode": [3559],
        "valid_from_run": [dt.date(2026, 10, 14)],
        "valid_to_run": [None],
        "lastpricedate": [None],
    })

    res = candidate_intervals(
        df,
        categories=["Domestic Common Stock"],
        excluded_siccodes=[6770],
        window_years=10,
    )

    assert len(res) == 0


def test_target_duplicates_detected_as_mismatch() -> None:
    df_oracle = pl.DataFrame({
        "security_id": ["S1"],
        "candidate_from": [dt.date(1900, 1, 1)],
        "candidate_to": [dt.date(2036, 10, 27)],
    })
    df_target_dup = pl.DataFrame({
        "security_id": ["S1", "S1"],
        "candidate_from": [dt.date(1900, 1, 1), dt.date(1900, 1, 1)],
        "candidate_to": [dt.date(2036, 10, 27), dt.date(2036, 10, 27)],
    })

    res = compare_candidate_intervals(df_oracle, df_target_dup)

    assert not res.is_match
    assert res.n_oracle == 1
    assert res.n_target == 2
    assert res.n_matched == 2


def test_scan_raw_tickers_filters_sep_and_selects_fields() -> None:
    from pyiceberg.expressions import EqualTo

    class MockTable:
        def __init__(self):
            self.filter_arg = None
            self.fields_arg = None

        def scan(self, row_filter=None, selected_fields=None):
            self.filter_arg = row_filter
            self.fields_arg = selected_fields
            return self

    mock_tbl = MockTable()
    _scan_raw_tickers(mock_tbl)

    assert mock_tbl.filter_arg == EqualTo("source_table", "SEP")
    expected_fields = {
        "permaticker",
        "source_table",
        "category",
        "siccode",
        "valid_from_run",
        "valid_to_run",
        "lastpricedate",
    }
    assert set(mock_tbl.fields_arg) == expected_fields
