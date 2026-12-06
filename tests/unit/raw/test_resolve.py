from datetime import date
import os
from pathlib import Path
import sys

_CONDA_PREFIX = "/home/sc/miniconda3/envs/alpha-dsl"
os.environ["JAVA_HOME"] = _CONDA_PREFIX
os.environ["PATH"] = f"{_CONDA_PREFIX}/bin:{os.environ.get('PATH', '')}"
os.environ["PYSPARK_PYTHON"] = sys.executable
os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable

import pytest
pytest.importorskip("pyspark")
from pyspark.sql import SparkSession

from pipelines.raw.scd2.resolve import resolve_permaticker
from pipelines.raw.scd2.spec import ResolveSpec

D = date.fromisoformat
TICKERS_SCHEMA = (
    "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, "
    "firstquarter date, valid_from_run date, valid_to_run date"
)


@pytest.fixture(scope="module")
def spark():
    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


def tickers(spark, rows):
    return spark.createDataFrame(rows, TICKERS_SCHEMA)


def facts(spark, rows):
    return spark.createDataFrame(rows, "ticker string, date date")


def test_priority_first_table_wins(spark):
    spec = ResolveSpec(["SEP", "SFP"], "date", "price")
    t = tickers(spark, [
        ("SEP", 1, "ABC", D("2020-01-01"), D("2020-12-31"), None, D("2020-01-01"), None),
        ("SFP", 2, "ABC", D("2020-01-01"), D("2020-12-31"), None, D("2020-01-01"), None),
    ])
    resolved, unresolved = resolve_permaticker(facts(spark, [("ABC", D("2020-06-01"))]), t, D("2020-06-01"), spec)
    assert [r.permaticker for r in resolved.collect()] == [1]
    assert unresolved.count() == 0


def test_priority_falls_back_when_first_has_no_candidate(spark):
    spec = ResolveSpec(["SEP", "SFP"], "date", "price")
    t = tickers(spark, [
        ("SFP", 2, "ABC", D("2020-01-01"), D("2020-12-31"), None, D("2020-01-01"), None),
    ])
    resolved, unresolved = resolve_permaticker(facts(spark, [("ABC", D("2020-06-01"))]), t, D("2020-06-01"), spec)
    assert [r.permaticker for r in resolved.collect()] == [2]
    assert unresolved.count() == 0


def test_priority_ambiguous_within_same_table_unchanged(spark):
    spec = ResolveSpec(["SEP", "SFP"], "date", "price")
    t = tickers(spark, [
        ("SEP", 1, "ABC", D("2020-01-01"), D("2020-12-31"), None, D("2020-01-01"), None),
        ("SEP", 3, "ABC", D("2020-01-01"), D("2020-12-31"), None, D("2020-01-01"), None),
    ])
    resolved, unresolved = resolve_permaticker(facts(spark, [("ABC", D("2020-06-01"))]), t, D("2020-06-01"), spec)
    assert resolved.count() == 0
    assert [r.reason for r in unresolved.collect()] == ["ambiguous"]


def test_single_table_spec_unchanged(spark):
    spec = ResolveSpec("SEP", "date", "price")
    t = tickers(spark, [
        ("SEP", 1, "ABC", D("2020-01-01"), D("2020-12-31"), None, D("2020-01-01"), None),
        ("SFP", 2, "ABC", D("2020-01-01"), D("2020-12-31"), None, D("2020-01-01"), None),
    ])
    resolved, unresolved = resolve_permaticker(facts(spark, [("ABC", D("2020-06-01"))]), t, D("2020-06-01"), spec)
    assert [r.permaticker for r in resolved.collect()] == [1]
    assert unresolved.count() == 0
