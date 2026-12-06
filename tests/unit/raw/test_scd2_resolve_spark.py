import os
import sys
os.environ["PYSPARK_PYTHON"] = sys.executable
os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable

from datetime import date

import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession  # noqa: E402

from pipelines.raw.scd2.resolve import resolve_permaticker  # noqa: E402
from pipelines.raw.scd2.spec import ResolveSpec  # noqa: E402

D = date.fromisoformat
PRICE = ResolveSpec("SEP", "date", "price")
TICKERS_SCHEMA = ("source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, "
                  "firstquarter date, valid_from_run date, valid_to_run date")


@pytest.fixture(scope="module")
def spark():
    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


def tickers(spark, rows):
    return spark.createDataFrame(rows, TICKERS_SCHEMA)


def facts(spark, rows):
    return spark.createDataFrame(rows, "ticker string, date date")


def test_renamed_ticker_still_resolves_after_the_tickers_snapshot_moved_on(spark):
    t = tickers(spark, [
        ("SEP", 110836, "QNCX", D("2019-05-09"), None, None, D("2026-10-07"), D("2026-10-13")),
        ("SEP", 110836, "IRLA", D("2019-05-09"), None, None, D("2026-10-13"), None),
    ])
    resolved, unresolved = resolve_permaticker(facts(spark, [("QNCX", D("2026-10-09"))]), t, D("2026-10-13"), PRICE)
    assert [r.permaticker for r in resolved.collect()] == [110836]
    assert unresolved.count() == 0


def test_reused_ticker_goes_to_the_company_whose_window_contains_the_date(spark):
    t = tickers(spark, [
        ("SEP", 1, "XYZ", D("2010-01-04"), D("2015-06-30"), None, D("2026-10-20"), None),
        ("SEP", 2, "XYZ", D("2018-01-02"), None, None, D("2026-10-20"), None),
    ])
    resolved, _ = resolve_permaticker(facts(spark, [("XYZ", D("2012-03-01")), ("XYZ", D("2020-03-02"))]), t, D("2026-10-21"), PRICE)
    assert sorted((str(r.date), r.permaticker) for r in resolved.collect()) == [("2012-03-01", 1), ("2020-03-02", 2)]


def test_versions_after_the_run_are_invisible(spark):
    t = tickers(spark, [("SEP", 7, "NEW", D("2026-01-02"), None, None, D("2026-10-22"), None)])
    _, unresolved = resolve_permaticker(facts(spark, [("NEW", D("2026-10-15"))]), t, D("2026-10-21"), PRICE)
    assert [r.reason for r in unresolved.collect()] == ["no_ticker"]


def test_outside_window_and_ambiguous(spark):
    t = tickers(spark, [
        ("SEP", 1, "AAA", D("2020-01-02"), D("2020-12-31"), None, D("2026-10-20"), None),
        ("SEP", 2, "BBB", D("2020-01-02"), None, None, D("2026-10-20"), None),
        ("SEP", 3, "BBB", D("2020-01-02"), None, None, D("2026-10-20"), None),
    ])
    _, unresolved = resolve_permaticker(facts(spark, [("AAA", D("2023-01-03")), ("BBB", D("2023-01-03"))]), t, D("2026-10-21"), PRICE)
    assert sorted((r.ticker, r.reason) for r in unresolved.collect()) == [("AAA", "outside_window"), ("BBB", "ambiguous")]


def test_filing_window_allows_180_days_around_trading(spark):
    t = tickers(spark, [("SEP", 9, "FIL", D("2020-06-01"), D("2021-06-01"), None, D("2026-10-20"), None)])
    spec = ResolveSpec("SEP", "date", "filing")
    resolved, _ = resolve_permaticker(facts(spark, [("FIL", D("2020-01-15")), ("FIL", D("2021-11-01"))]), t, D("2026-10-21"), spec)
    assert resolved.count() == 2


def test_duplicate_rows_preserved_and_null_ticker_unresolved(spark):
    t = tickers(spark, [("SEP", 100, "AAPL", D("2020-01-01"), None, None, D("2020-01-01"), None)])
    df = facts(spark, [("AAPL", D("2020-05-01")), ("AAPL", D("2020-05-01")), (None, D("2020-05-01"))])
    resolved, unresolved = resolve_permaticker(df, t, D("2020-05-02"), PRICE)
    assert resolved.count() == 2
    assert [r.permaticker for r in resolved.collect()] == [100, 100]
    assert unresolved.count() == 1
    unresolved_rows = unresolved.collect()
    assert unresolved_rows[0].ticker is None
    assert unresolved_rows[0].reason == "no_ticker"


def test_an_sfp_ticker_resolves_only_when_sfp_is_allowed(spark):
    t = tickers(spark, [
        ("SFP", 118691, "SPY", D("1993-01-29"), None, None, D("2026-01-01"), None),
    ])
    act = facts(spark, [("SPY", D("2026-09-18"))])

    spec_sep_only = ResolveSpec("SEP", "date", "price")
    _, unresolved = resolve_permaticker(act, t, D("2026-09-19"), spec_sep_only)
    assert [r.reason for r in unresolved.collect()] == ["no_ticker"]

    spec_both = ResolveSpec(["SEP", "SFP"], "date", "price")
    resolved, unresolved_both = resolve_permaticker(act, t, D("2026-09-19"), spec_both)
    assert [r.permaticker for r in resolved.collect()] == [118691]
    assert unresolved_both.count() == 0


def test_valid_to_uses_as_of(spark):
    r = D("2026-10-20")
    r_prev = D("2026-10-19")
    t = tickers(spark, [
        ("SEP", 1, "ABC", D("2020-01-01"), None, None, D("2026-01-01"), r),
        ("SEP", 2, "ABC", D("2020-01-01"), None, None, D("2026-01-01"), D("2026-05-01")),
    ])
    fact_df = facts(spark, [("ABC", D("2026-03-01"))])

    res_prev, unres_prev = resolve_permaticker(fact_df, t, as_of=r_prev, spec=PRICE)
    assert [row.permaticker for row in res_prev.collect()] == [1]
    assert unres_prev.count() == 0

    res_r, unres_r = resolve_permaticker(fact_df, t, as_of=r, spec=PRICE)
    assert res_r.count() == 0
    assert [row.reason for row in unres_r.collect()] == ["ambiguous"]


