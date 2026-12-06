from __future__ import annotations

import datetime as dt

import pytest

pyiceberg = pytest.importorskip(
    "pyiceberg", reason="pyiceberg is only installed in the `airflow` service image"
)
pytest.importorskip("pyarrow", reason="pyiceberg needs pyarrow to materialize a scan")

from pyiceberg.catalog import load_catalog  # noqa: E402
from pyiceberg.expressions import And, GreaterThanOrEqual, LessThanOrEqual  # noqa: E402

from alpha_engine.iceberg_reader import (  # noqa: E402
    DATA_BUILD_ID_PROPERTY,
    ENGINE_TABLES,
    latest_common_build_id,
    pin,
)


@pytest.fixture(scope="module")
def catalog():
    return load_catalog("default")


@pytest.fixture(scope="module")
def stamped_build_id(catalog) -> str:
    from pipelines.modeling.build_log import latest_build
    row = latest_build(catalog)
    if row is not None:
        return row.data_build_id
    return latest_common_build_id(catalog, ENGINE_TABLES)


def test_security_id_is_the_required_key_of_both_security_tables(catalog):
    for name in (
        "curated.curated_fields_price_daily",
        "curated.curated_fields_vwap_daily",
        "curated.curated_fields_fundamental_daily",
        "curated.curated_fields_group_daily",
        "curated.curated_fields_ratios_daily",
        "curated.curated_fields_rolling_daily",
        "curated.curated_universe_membership",
    ):
        names = {f.name for f in catalog.load_table(name).schema().fields}
        assert {"date", "security_id"} <= names, name


def test_latest_common_build_id_finds_the_shared_anchor(catalog):
    per_table = [
        {
            snapshot.summary.additional_properties.get(DATA_BUILD_ID_PROPERTY)
            for snapshot in catalog.load_table(t).metadata.snapshots
            if snapshot.summary.additional_properties.get(DATA_BUILD_ID_PROPERTY) is not None
        }
        for t in ENGINE_TABLES
    ]
    common = set.intersection(*per_table)
    assert common
    from pipelines.modeling.build_log import latest_build
    assert latest_common_build_id(catalog, ENGINE_TABLES) == latest_build(catalog).data_build_id


def test_latest_build_snapshot_ids_resolve_on_every_engine_table(catalog):
    from pipelines.modeling.build_log import latest_build

    row = latest_build(catalog)
    assert row is not None, "curated_build_log phải có ít nhất một dòng sổ build"

    for table_name in ENGINE_TABLES:
        qualified = table_name if table_name.startswith("curated.") else f"curated.{table_name}"
        assert qualified in row.snapshot_ids, f"{qualified} thiếu trong latest_build.snapshot_ids"
        snap_id = row.snapshot_ids[qualified]
        table = catalog.load_table(table_name)
        snapshot_ids_in_metadata = {s.snapshot_id for s in table.metadata.snapshots}
        assert snap_id in snapshot_ids_in_metadata, (
            f"{qualified} snapshot_id {snap_id} từ sổ build không tồn tại trong metadata.snapshots"
        )


def test_latest_common_build_id_fails_clearly_when_a_table_never_stamped(catalog):
    with pytest.raises(ValueError):
        latest_common_build_id(catalog, [*ENGINE_TABLES, "curated_pit_test.__pit_test_fundamental"])


def test_pinned_scan_reads_alpha_fields_with_row_filter_and_selected_fields(catalog, stamped_build_id):
    pinned = pin(catalog, ENGINE_TABLES, stamped_build_id)
    price_mart = "curated.curated_fields_price_daily"
    table = catalog.load_table(price_mart)

    bounds = table.scan(snapshot_id=pinned[price_mart],
                         selected_fields=("date",)).to_arrow()
    max_date = bounds.column("date").to_pylist()
    max_date = max(d for d in max_date if d is not None)
    win_start = max_date - dt.timedelta(days=30)

    selected_fields = ("date", "security_id", "raw_close", "price_basis_factor")
    scan = table.scan(
        snapshot_id=pinned[price_mart],
        row_filter=And(GreaterThanOrEqual("date", win_start),
                        LessThanOrEqual("date", max_date)),
        selected_fields=selected_fields,
    )
    frame = scan.to_arrow()

    assert frame.num_rows > 0, "row_filter window must not be empty on real data"
    assert set(frame.column_names) == set(selected_fields), \
        "selected_fields must be exactly what came back -- proves column pruning"
    dates = frame.column("date").to_pylist()
    assert all(win_start <= d <= max_date for d in dates), "row_filter must actually bound the scan"


def test_pinned_scan_reads_macro_daily_grain_date_only(catalog, stamped_build_id):
    pinned = pin(catalog, ENGINE_TABLES, stamped_build_id)
    table = catalog.load_table("curated.curated_macro_daily")

    selected_fields = ("date", "fed_funds_rate", "us_cpi_all")
    scan = table.scan(snapshot_id=pinned["curated.curated_macro_daily"], selected_fields=selected_fields)
    frame = scan.to_arrow()

    assert frame.num_rows > 0
    assert set(frame.column_names) == set(selected_fields)
    assert "symbol" not in frame.column_names


def test_pinned_scan_reads_universe_membership(catalog, stamped_build_id):
    pinned = pin(catalog, ENGINE_TABLES, stamped_build_id)
    table = catalog.load_table("curated.curated_universe_membership")

    selected_fields = (
        "date",
        "security_id",
        "in_top3000",
        "in_top2000",
        "in_top1000",
        "in_top500",
        "in_top200",
        "in_topsp500",
    )
    scan = table.scan(snapshot_id=pinned["curated.curated_universe_membership"], selected_fields=selected_fields)
    frame = scan.to_arrow()

    assert frame.num_rows > 0
    assert set(frame.column_names) == set(selected_fields)


def test_pinned_scan_reads_dim_date(catalog, stamped_build_id):
    pinned = pin(catalog, ENGINE_TABLES, stamped_build_id)
    table = catalog.load_table("curated.curated_dim_date")

    selected_fields = ("date", "is_trading_day", "next_trading_day")
    scan = table.scan(snapshot_id=pinned["curated.curated_dim_date"], selected_fields=selected_fields)
    frame = scan.to_arrow()

    assert frame.num_rows > 0
    assert set(frame.column_names) == set(selected_fields)
