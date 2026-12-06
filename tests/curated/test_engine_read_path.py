import datetime as dt
import pytest

pyiceberg = pytest.importorskip("pyiceberg")
pytest.importorskip("polars")

from pyiceberg.catalog import load_catalog  # noqa: E402
from alpha_engine.iceberg_reader import ENGINE_TABLES, latest_common_build_id, load_fields  # noqa: E402
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL  # noqa: E402


@pytest.fixture(scope="module")
def catalog():
    return load_catalog("default")


@pytest.fixture(scope="module")
def build_id(catalog):
    from pipelines.modeling.build_log import latest_build
    row = latest_build(catalog)
    if row is not None:
        return row.data_build_id
    return latest_common_build_id(catalog, ENGINE_TABLES)


def test_engine_tables_are_the_nine_from_spec() -> None:
    assert ENGINE_TABLES == [
        "curated.curated_fields_price_daily",
        "curated.curated_fields_vwap_daily",
        "curated.curated_fields_fundamental_daily",
        "curated.curated_fields_group_daily",
        "curated.curated_fields_ratios_daily",
        "curated.curated_fields_rolling_daily",
        "curated.curated_macro_daily",
        "curated.curated_universe_membership",
        "curated.curated_dim_date",
    ]


def test_load_fields_returns_tall_frame_with_provenance(catalog, build_id):
    frame, prov = load_fields(
        catalog, fields=["close"],
        win_start=dt.date(2026, 1, 2), end_date=dt.date(2026, 8, 17))
    assert set(frame.columns) == {"date", "security_id", "close", BASIS_PRICE_COL, BASIS_SPLIT_COL}
    assert frame.height > 0
    assert prov.data_build_id == build_id
    assert set(prov.source_snapshot_ids) == {"curated.curated_fields_price_daily"}


def test_macro_field_is_broadcast_on_date(catalog, build_id):
    frame, _ = load_fields(
        catalog, fields=["close", "yield_2y"],
        win_start=dt.date(2026, 1, 2), end_date=dt.date(2026, 8, 17))
    per_day = frame.group_by("date").agg(
        __import__("polars").col("yield_2y").n_unique().alias("n"))
    assert per_day.filter(__import__("polars").col("n") > 1).height == 0
