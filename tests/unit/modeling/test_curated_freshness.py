import datetime as dt

import pytest

from common.publication_calendar import ET_ZONE
from pipelines.landing.slots import build_slots
from pipelines.modeling.build_log import BuildRow
from pipelines.modeling.curated_freshness import (
    Alert,
    assert_macro_content,
    family_deadlines,
    macro_latest_value_dates,
    overdue,
    resolve_pinned_ds,
    stale_series,
)


def test_returns_the_shared_date_when_every_mart_agrees():
    ds = resolve_pinned_ds(
        {
            "curated.curated_universe_membership": dt.date(2026, 9, 14),
            "curated.curated_fields_price_daily": dt.date(2026, 9, 14),
        }
    )

    assert ds == dt.date(2026, 9, 14)


def test_rejects_a_mart_that_lags_the_others():
    with pytest.raises(ValueError) as excinfo:
        resolve_pinned_ds(
            {
                "curated.curated_universe_membership": dt.date(2026, 9, 14),
                "curated.curated_fields_price_daily": dt.date(2026, 9, 11),
            }
        )

    message = str(excinfo.value)
    assert "curated.curated_fields_price_daily" in message
    assert "2026-09-11" in message
    assert "2026-09-14" in message


def test_rejects_an_empty_mart():
    with pytest.raises(ValueError) as excinfo:
        resolve_pinned_ds(
            {
                "curated.curated_universe_membership": dt.date(2026, 9, 14),
                "curated.curated_fields_price_daily": None,
            }
        )

    assert "curated.curated_fields_price_daily" in str(excinfo.value)


def test_rejects_an_empty_mapping_rather_than_inventing_a_date():
    with pytest.raises(ValueError):
        resolve_pinned_ds({})


SEP_2026_TRADING_DAYS = [
    dt.date(2026, 9, 8),
    dt.date(2026, 9, 9),
    dt.date(2026, 9, 10),
    dt.date(2026, 9, 11),
    dt.date(2026, 9, 14),
    dt.date(2026, 9, 15),
]


def test_counts_sessions_not_calendar_days():
    from pipelines.modeling.curated_freshness import trading_days_behind

    behind = trading_days_behind(
        ds=dt.date(2026, 9, 11), today=dt.date(2026, 9, 14), trading_days=SEP_2026_TRADING_DAYS
    )

    assert behind == 0


def test_a_mart_holding_the_last_closed_session_is_not_behind():
    from pipelines.modeling.curated_freshness import trading_days_behind

    assert (
        trading_days_behind(
            ds=dt.date(2026, 9, 14), today=dt.date(2026, 9, 15), trading_days=SEP_2026_TRADING_DAYS
        )
        == 0
    )


def test_assert_fresh_passes_within_the_threshold():
    from pipelines.modeling.curated_freshness import assert_fresh

    assert_fresh(
        ds=dt.date(2026, 9, 14),
        today=dt.date(2026, 9, 15),
        trading_days=SEP_2026_TRADING_DAYS,
        max_behind=0,
    )


def test_assert_fresh_catches_the_2026_09_15_incident():
    from pipelines.modeling.curated_freshness import assert_fresh

    with pytest.raises(ValueError) as excinfo:
        assert_fresh(
            ds=dt.date(2026, 9, 11),
            today=dt.date(2026, 9, 15),
            trading_days=SEP_2026_TRADING_DAYS,
            max_behind=0,
        )

    message = str(excinfo.value)
    assert "2026-09-11" in message
    assert "1 phiên" in message


def test_a_calendar_that_stalls_with_the_mart_still_raises():
    from pipelines.modeling.curated_freshness import trading_days_behind

    stalled_calendar = [d for d in SEP_2026_TRADING_DAYS if d <= dt.date(2026, 9, 11)]

    behind = trading_days_behind(
        ds=dt.date(2026, 9, 11), today=dt.date(2026, 9, 15), trading_days=stalled_calendar
    )

    assert behind == 1, "09-14 là T2 -> phải suy ra được dù lịch không chứa nó"


def test_extrapolation_does_not_count_weekends():
    from pipelines.modeling.curated_freshness import trading_days_behind

    stalled_calendar = [dt.date(2026, 9, 11)]

    behind = trading_days_behind(
        ds=dt.date(2026, 9, 11), today=dt.date(2026, 9, 19), trading_days=stalled_calendar
    )

    assert behind == 5


def test_a_healthy_mart_never_extrapolates():
    from pipelines.modeling.curated_freshness import trading_days_behind

    assert (
        trading_days_behind(
            ds=dt.date(2026, 9, 14), today=dt.date(2026, 9, 15), trading_days=SEP_2026_TRADING_DAYS
        )
        == 0
    )


def test_macro_content_passes_when_every_field_has_a_value_at_ds():
    assert_macro_content(
        latest_value_dates={
            "fed_funds_rate": dt.date(2026, 9, 21),
            "yield_10y": dt.date(2026, 9, 21),
        },
        ds=dt.date(2026, 9, 21),
    ) is None


def test_macro_content_rejects_a_field_that_is_null_everywhere():
    with pytest.raises(ValueError, match="không có giá trị nào") as err:
        assert_macro_content(
            latest_value_dates={
                "fed_funds_rate": dt.date(2026, 9, 21),
                "yield_10y": None,
                "yield_30y": None,
            },
            ds=dt.date(2026, 9, 21),
        )

    assert "yield_10y" in str(err.value)
    assert "yield_30y" in str(err.value)


def test_macro_content_rejects_when_no_field_reaches_ds():
    with pytest.raises(ValueError, match="KHÔNG field macro nào có giá trị tại ds") as err:
        assert_macro_content(
            latest_value_dates={
                "fed_funds_rate": dt.date(2026, 3, 1),
                "us_cpi_all": dt.date(2026, 3, 1),
                "yield_10y": dt.date(2026, 3, 1),
            },
            ds=dt.date(2026, 9, 21),
        )

    message = str(err.value)
    assert "2026-03-01" in message
    assert "fed_funds_rate=2026-03-01" in message


def test_macro_content_tolerates_a_quarterly_series_lagging_alone():
    assert_macro_content(
        latest_value_dates={
            "fed_funds_rate": dt.date(2026, 9, 21),
            "yield_10y": dt.date(2026, 9, 21),
            "us_gdp_nominal": dt.date(2026, 6, 30),
            "us_gdp_real_growth": dt.date(2026, 6, 30),
        },
        ds=dt.date(2026, 9, 21),
    ) is None


def test_macro_content_requires_at_least_one_field_to_measure():
    with pytest.raises(ValueError, match="không có field nào"):
        assert_macro_content(latest_value_dates={}, ds=dt.date(2026, 9, 21))


def test_family_deadlines_macro_session_d():
    session_d = dt.date(2026, 10, 14)
    slots = build_slots()
    family_endpoints = {
        "curated_macro_daily": frozenset({"sharadar.stocks", "fred.SOFR"}),
    }
    deadlines = family_deadlines(slots, family_endpoints, session=session_d)
    assert "curated_macro_daily" in deadlines
    assert deadlines["curated_macro_daily"] == dt.datetime(2026, 10, 15, 8, 45, tzinfo=ET_ZONE)


def test_family_deadlines_equity_and_vwap():
    session_d = dt.date(2026, 10, 14)
    slots = build_slots()
    family_endpoints = {
        "curated_fields_price_daily": frozenset({"sharadar.stocks", "sharadar.daily"}),
        "curated_fields_vwap_daily": frozenset({"sharadar.stocks", "alpaca.daily_bars"}),
    }
    deadlines = family_deadlines(slots, family_endpoints, session=session_d)
    assert deadlines["curated_fields_price_daily"] == dt.datetime(2026, 10, 15, 0, 45, tzinfo=ET_ZONE)
    assert deadlines["curated_fields_vwap_daily"] == dt.datetime(2026, 10, 15, 1, 30, tzinfo=ET_ZONE)


def test_overdue_price_alert_high_at_0900_d_plus_1():
    session_d = dt.date(2026, 10, 14)
    deadlines = {
        "curated_fields_price_daily": dt.datetime(2026, 10, 14, 20, 15, tzinfo=ET_ZONE),
        "curated_fields_ratios_daily": dt.datetime(2026, 10, 14, 20, 15, tzinfo=ET_ZONE),
    }
    build_row = BuildRow(
        data_build_id="2026-10-15T08-00-00Z",
        finished_at=dt.datetime(2026, 10, 15, 8, 0, tzinfo=dt.timezone.utc),
        snapshot_ids={},
        ready_through={
            "curated_fields_price_daily": dt.date(2026, 10, 13),
            "curated_fields_ratios_daily": dt.date(2026, 10, 13),
        },
        endpoint_watermark={},
    )
    now = dt.datetime(2026, 10, 15, 9, 0, tzinfo=ET_ZONE)
    alerts = overdue(build_row, deadlines, now=now, expected_session=session_d)

    price_alerts = [a for a in alerts if a.table == "curated_fields_price_daily"]
    assert len(price_alerts) == 1
    assert price_alerts[0].level == "high"
    assert price_alerts[0].ready_through == dt.date(2026, 10, 13)
    assert price_alerts[0].expected_session == session_d

    ratios_alerts = [a for a in alerts if a.table == "curated_fields_ratios_daily"]
    assert len(ratios_alerts) == 1
    assert ratios_alerts[0].level == "normal"
    assert ratios_alerts[0].ready_through == dt.date(2026, 10, 13)
    assert ratios_alerts[0].expected_session == session_d


def test_overdue_no_alert_when_ready():
    session_d = dt.date(2026, 10, 14)
    deadlines = {
        "curated_fields_price_daily": dt.datetime(2026, 10, 14, 20, 15, tzinfo=ET_ZONE),
    }
    build_row = BuildRow(
        data_build_id="2026-10-15T08-00-00Z",
        finished_at=dt.datetime(2026, 10, 15, 8, 0, tzinfo=dt.timezone.utc),
        snapshot_ids={},
        ready_through={
            "curated_fields_price_daily": session_d,
        },
        endpoint_watermark={},
    )
    now = dt.datetime(2026, 10, 15, 9, 0, tzinfo=ET_ZONE)
    alerts = overdue(build_row, deadlines, now=now, expected_session=session_d)
    assert len(alerts) == 0


def test_stale_series_icsa_older_than_14_days():
    today = dt.date(2026, 10, 15)
    macro_rows = {
        "ICSA": dt.date(2026, 9, 30),
        "SOFR": dt.date(2026, 10, 14),
    }
    alerts = stale_series(macro_rows, today=today)
    icsa_alerts = [a for a in alerts if a.table == "ICSA"]
    assert len(icsa_alerts) == 1
    assert icsa_alerts[0].level == "normal"
    assert icsa_alerts[0].ready_through == dt.date(2026, 9, 30)


def test_stale_series_within_threshold():
    today = dt.date(2026, 10, 15)
    macro_rows = {
        "ICSA": dt.date(2026, 10, 5),
    }
    alerts = stale_series(macro_rows, today=today)
    assert len(alerts) == 0


def test_stale_series_monday_morning_friday_data_no_false_alert():
    monday = dt.date(2026, 10, 19)
    friday = dt.date(2026, 10, 16)
    macro_rows = {
        "SOFR": friday,
        "DFF": friday,
        "fed_funds_rate": friday,
        "yield_10y": friday,
        "ICSA": dt.date(2026, 10, 8),
        "CPIAUCSL": dt.date(2026, 9, 1),
    }
    alerts = stale_series(macro_rows, today=monday)
    assert len(alerts) == 0

    stale_macro_rows = dict(macro_rows)
    stale_macro_rows["ICSA"] = dt.date(2026, 9, 30)
    stale_alerts = stale_series(stale_macro_rows, today=monday)
    assert len(stale_alerts) == 1
    assert stale_alerts[0].table == "ICSA"
    assert stale_alerts[0].level == "normal"


class _MockScan:
    def __init__(self, df, use_arrow_only: bool = False):
        self._df = df
        self._use_arrow_only = use_arrow_only

    def to_arrow(self):
        return self._df.to_arrow()

    def to_polars(self):
        if self._use_arrow_only:
            raise AttributeError("Scan does not support to_polars directly")
        return self._df


class _MockTable:
    def __init__(self, name: str, df, use_arrow_only: bool = False):
        self._table_name = name
        self._df = df
        self._use_arrow_only = use_arrow_only
        self.last_snapshot_id = None
        self.last_selected_fields = None

    def name(self):
        return tuple(self._table_name.split("."))

    def scan(self, snapshot_id: int, selected_fields: tuple[str, ...]):
        self.last_snapshot_id = snapshot_id
        self.last_selected_fields = selected_fields
        fields = [f for f in selected_fields if f in self._df.columns]
        return _MockScan(self._df.select(fields), use_arrow_only=self._use_arrow_only)


def test_macro_latest_value_dates_scan_and_values():
    import polars as pl

    df = pl.DataFrame(
        {
            "date": [
                dt.date(2026, 9, 8),
                dt.date(2026, 9, 9),
                dt.date(2026, 9, 10),
                dt.date(2026, 9, 11),
            ],
            "scattered_nulls": [1.0, None, 2.5, None],
            "all_nulls": [None, None, None, None],
            "nan_last": [0.5, None, 1.2, float("nan")],
            "regular_col": [10.0, 20.0, 30.0, 40.0],
        },
        schema={
            "date": pl.Date,
            "scattered_nulls": pl.Float64,
            "all_nulls": pl.Float64,
            "nan_last": pl.Float64,
            "regular_col": pl.Float64,
        },
    )
    table = _MockTable("curated.curated_macro_daily", df)
    columns = ["scattered_nulls", "all_nulls", "nan_last", "regular_col"]

    result = macro_latest_value_dates(
        table=table,
        snapshot_id=987654321,
        columns=columns,
    )

    assert table.last_snapshot_id == 987654321
    assert table.last_selected_fields == ("date", "scattered_nulls", "all_nulls", "nan_last", "regular_col")

    expected = {
        "scattered_nulls": dt.date(2026, 9, 10),
        "all_nulls": None,
        "nan_last": dt.date(2026, 9, 11),
        "regular_col": dt.date(2026, 9, 11),
    }
    assert result == expected


def test_macro_latest_value_dates_empty_columns():
    import polars as pl

    df = pl.DataFrame({"date": [dt.date(2026, 9, 8)]}, schema={"date": pl.Date})
    table = _MockTable("curated.curated_macro_daily", df)

    result = macro_latest_value_dates(table=table, snapshot_id=123, columns=[])
    assert result == {}


def test_macro_latest_value_dates_snapshot_none_raises_value_error():
    import polars as pl

    df = pl.DataFrame({"date": [dt.date(2026, 9, 8)]}, schema={"date": pl.Date})
    table = _MockTable("curated.curated_macro_daily", df)

    with pytest.raises(ValueError) as excinfo:
        macro_latest_value_dates(table=table, snapshot_id=None, columns=["col1"])

    msg = str(excinfo.value)
    assert "curated.curated_macro_daily" in msg
    assert "snapshot_id" in msg


def test_macro_latest_value_dates_to_arrow_compatibility():
    import polars as pl

    df = pl.DataFrame(
        {
            "date": [dt.date(2026, 9, 10), dt.date(2026, 9, 11)],
            "col_a": [1.0, 2.0],
        },
        schema={"date": pl.Date, "col_a": pl.Float64},
    )
    class _ArrowOnlyScan:
        def __init__(self, polars_df):
            self._df = polars_df

        def to_arrow(self):
            return self._df.to_arrow()

    class _ArrowOnlyTable:
        def name(self):
            return ("curated", "curated_macro_daily")

        def scan(self, snapshot_id: int, selected_fields: tuple[str, ...]):
            return _ArrowOnlyScan(df)

    res = macro_latest_value_dates(_ArrowOnlyTable(), 456, ["col_a"])
    assert res == {"col_a": dt.date(2026, 9, 11)}


def test_macro_latest_value_dates_empty_table():
    import polars as pl

    df = pl.DataFrame(
        {"date": [], "col_a": [], "col_b": []},
        schema={"date": pl.Date, "col_a": pl.Float64, "col_b": pl.Float64},
    )
    table = _MockTable("curated.curated_macro_daily", df)
    res = macro_latest_value_dates(table, 789, ["col_a", "col_b"])
    assert res == {"col_a": None, "col_b": None}


