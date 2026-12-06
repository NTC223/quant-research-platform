from __future__ import annotations

import datetime as dt
import pytest

from pipelines.modeling.build_log import (
    BuildRow,
    build_by_id,
    ensure_build_log_table,
    latest_build,
    latest_build_before,
    record_build,
)
from pipelines.modeling.stamp_build_id import stamp

UTC = dt.timezone.utc


def test_carry_forward_unbuilt_tables(catalog):
    row1 = BuildRow(
        data_build_id="2026-10-17T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 10, 0, tzinfo=UTC),
        snapshot_ids={
            "curated.curated_fields_price_daily": 100,
            "curated.curated_fields_fundamental_daily": 200,
        },
        ready_through={
            "curated.curated_fields_price_daily": dt.date(2026, 10, 16),
            "curated.curated_fields_fundamental_daily": dt.date(2026, 10, 15),
        },
        endpoint_watermark={
            "sharadar.stocks": (dt.datetime(2026, 10, 17, 9, 30, tzinfo=UTC), dt.date(2026, 10, 16)),
        },
    )
    record_build(catalog, row1)

    row2 = BuildRow(
        data_build_id="2026-10-17T12-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 12, 0, tzinfo=UTC),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
        },
        ready_through={
            "curated.curated_fields_price_daily": dt.date(2026, 10, 17),
        },
        endpoint_watermark={
            "sharadar.stocks": (dt.datetime(2026, 10, 17, 11, 30, tzinfo=UTC), dt.date(2026, 10, 17)),
        },
    )
    record_build(catalog, row2)

    latest = latest_build(catalog)
    assert latest is not None
    assert latest.data_build_id == "2026-10-17T12-00-00Z"
    assert latest.snapshot_ids["curated.curated_fields_price_daily"] == 101
    assert latest.snapshot_ids["curated.curated_fields_fundamental_daily"] == 200
    assert latest.ready_through["curated.curated_fields_price_daily"] == dt.date(2026, 10, 17)
    assert latest.ready_through["curated.curated_fields_fundamental_daily"] == dt.date(2026, 10, 15)


def test_ready_through_never_decreases(catalog):
    row1 = BuildRow(
        data_build_id="2026-10-17T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 10, 0, tzinfo=UTC),
        snapshot_ids={"curated.curated_fields_price_daily": 100},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 16)},
        endpoint_watermark={},
    )
    record_build(catalog, row1)

    row2 = BuildRow(
        data_build_id="2026-10-17T12-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 12, 0, tzinfo=UTC),
        snapshot_ids={"curated.curated_fields_price_daily": 101},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 15)},
        endpoint_watermark={},
    )
    with pytest.raises(ValueError, match="cannot decrease"):
        record_build(catalog, row2)


def test_record_is_single_commit(catalog):
    tbl = ensure_build_log_table(catalog)
    initial_snapshots = len(tbl.metadata.snapshots)

    row1 = BuildRow(
        data_build_id="2026-10-17T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 10, 0, tzinfo=UTC),
        snapshot_ids={"curated.curated_fields_price_daily": 100},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 16)},
        endpoint_watermark={},
    )
    record_build(catalog, row1)
    assert len(tbl.metadata.snapshots) == initial_snapshots + 1

    row2 = BuildRow(
        data_build_id="2026-10-17T12-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 12, 0, tzinfo=UTC),
        snapshot_ids={"curated.curated_fields_price_daily": 101},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 16)},
        endpoint_watermark={},
    )
    record_build(catalog, row2)
    assert len(tbl.metadata.snapshots) == initial_snapshots + 2


def test_read_between_stamp_and_record_uses_previous_row(catalog, monkeypatch):
    from alpha_engine.iceberg_reader import load_fields

    price_tbl = "curated.curated_fields_price_daily"
    stamp([price_tbl], "2026-10-17T10-00-00Z", catalog=catalog)
    snap1 = catalog.load_table(price_tbl).current_snapshot().snapshot_id

    row1 = BuildRow(
        data_build_id="2026-10-17T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 10, 0, tzinfo=UTC),
        snapshot_ids={price_tbl: snap1},
        ready_through={price_tbl: dt.date(2026, 10, 16)},
        endpoint_watermark={},
    )
    record_build(catalog, row1)

    stamp([price_tbl], "2026-10-17T12-00-00Z", catalog=catalog)
    snap2 = catalog.load_table(price_tbl).current_snapshot().snapshot_id
    assert snap2 != snap1

    curr_build = latest_build(catalog)
    assert curr_build is not None
    assert curr_build.data_build_id == "2026-10-17T10-00-00Z"
    assert curr_build.snapshot_ids[price_tbl] == snap1

    scanned_snapshots = []

    class _MockScan:
        def __init__(self, table, selected_fields=None, row_filter=None, snapshot_id=None):
            self.snapshot_id = snapshot_id
            scanned_snapshots.append(snapshot_id)

        def to_arrow(self):
            import pyarrow as pa
            return pa.table({
                "date": [dt.date(2026, 10, 15)],
                "security_id": ["SEC1"],
                "raw_close": [100.0],
                "price_basis_factor": [1.0],
                "split_basis_factor": [1.0],
            })

    table_obj = catalog.load_table(price_tbl)
    monkeypatch.setattr(table_obj, "scan", lambda **kw: _MockScan(table_obj, **kw))

    df, prov = load_fields(
        catalog,
        fields=["close"],
        win_start=dt.date(2026, 1, 1),
        end_date=dt.date(2026, 10, 16),
    )

    assert df is not None and df.height > 0
    assert prov.data_build_id == "2026-10-17T10-00-00Z"
    assert prov.source_snapshot_ids[price_tbl] == snap1
    assert scanned_snapshots == [snap1], f"Expected scan at snap1 ({snap1}), got {scanned_snapshots}"


def test_record_build_collapses_bare_and_qualified_keys(catalog):
    row1 = BuildRow(
        data_build_id="2026-10-17T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 10, 0, tzinfo=UTC),
        snapshot_ids={"curated.curated_fields_price_daily": 100},
        ready_through={
            "curated.curated_fields_price_daily": dt.date(2026, 10, 15),
            "curated_fields_price_daily": dt.date(2026, 10, 15),
        },
        endpoint_watermark={},
    )
    record_build(catalog, row1)

    row2 = BuildRow(
        data_build_id="2026-10-17T12-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 12, 0, tzinfo=UTC),
        snapshot_ids={"curated.curated_fields_price_daily": 101},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 16)},
        endpoint_watermark={},
    )
    record_build(catalog, row2)

    latest = latest_build(catalog)
    assert latest is not None
    assert latest.ready_through == {"curated.curated_fields_price_daily": dt.date(2026, 10, 16)}
    assert all("." in k for k in latest.ready_through.keys())
    assert all("." in k for k in latest.snapshot_ids.keys())


def test_record_build_bare_key_decrease_still_rejected(catalog):
    row1 = BuildRow(
        data_build_id="2026-10-17T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 10, 0, tzinfo=UTC),
        snapshot_ids={"curated.curated_fields_price_daily": 100},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 16)},
        endpoint_watermark={},
    )
    record_build(catalog, row1)

    row2 = BuildRow(
        data_build_id="2026-10-17T12-00-00Z",
        finished_at=dt.datetime(2026, 10, 17, 12, 0, tzinfo=UTC),
        snapshot_ids={"curated.curated_fields_price_daily": 101},
        ready_through={"curated_fields_price_daily": dt.date(2026, 10, 15)},
        endpoint_watermark={},
    )
    with pytest.raises(ValueError, match="cannot decrease"):
        record_build(catalog, row2)


def test_latest_build_before(catalog):
    t1 = dt.datetime(2026, 10, 20, 8, 30, tzinfo=UTC)
    t2 = dt.datetime(2026, 10, 20, 9, 0, tzinfo=UTC)
    t3 = dt.datetime(2026, 10, 20, 9, 10, tzinfo=UTC)

    row1 = BuildRow(
        data_build_id="2026-10-20T08-30-00Z",
        finished_at=t1,
        snapshot_ids={"curated.curated_fields_price_daily": 100},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 19)},
        endpoint_watermark={},
    )
    record_build(catalog, row1)

    row2 = BuildRow(
        data_build_id="2026-10-20T09-00-00Z",
        finished_at=t2,
        snapshot_ids={"curated.curated_fields_price_daily": 101},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 19)},
        endpoint_watermark={},
    )
    record_build(catalog, row2)

    row3 = BuildRow(
        data_build_id="2026-10-20T09-10-00Z",
        finished_at=t3,
        snapshot_ids={"curated.curated_fields_price_daily": 102},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 19)},
        endpoint_watermark={},
    )
    record_build(catalog, row3)

    cutoff = dt.datetime(2026, 10, 20, 9, 5, tzinfo=UTC)
    b_before = latest_build_before(catalog, cutoff)
    assert b_before is not None
    assert b_before.data_build_id == "2026-10-20T09-00-00Z"

    b_early = latest_build_before(catalog, dt.datetime(2026, 10, 20, 8, 45, tzinfo=UTC))
    assert b_early is not None
    assert b_early.data_build_id == "2026-10-20T08-30-00Z"

    b_none = latest_build_before(catalog, dt.datetime(2026, 10, 20, 8, 0, tzinfo=UTC))
    assert b_none is None


