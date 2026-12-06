import datetime as dt
import re
from pathlib import Path

import pytest

from pipelines.modeling.stamp_build_id import (
    DATA_BUILD_ID_PROPERTY,
    new_build_id,
    stamp,
)


def test_build_id_is_sortable_utc():
    a = new_build_id()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}Z", a)
    b = new_build_id(dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc))
    assert a < b


def test_data_build_id_property_name_matches_the_engine_contract():
    assert DATA_BUILD_ID_PROPERTY == "data_build_id"


try:
    from tests.unit.modeling.conftest import MARTS
except ModuleNotFoundError:
    from conftest import MARTS

try:
    from pyiceberg.table import Table
except ImportError:
    Table = object  # type: ignore


def _summary_properties(table: Table) -> dict:
    return dict(table.current_snapshot().summary.additional_properties)


def _build_ids_in_history(table: Table) -> list[str]:
    return [
        snapshot.summary.additional_properties[DATA_BUILD_ID_PROPERTY]
        for snapshot in table.metadata.snapshots
        if DATA_BUILD_ID_PROPERTY in snapshot.summary.additional_properties
    ]


def test_stamp_writes_build_id_into_the_snapshot_summary(catalog):
    build_id = new_build_id(dt.datetime(2026, 7, 27, 3, 0, 0, tzinfo=dt.timezone.utc))

    stamp(MARTS, build_id, catalog=catalog)

    for identifier in MARTS:
        table = catalog.load_table(identifier)
        assert table.current_snapshot() is not None, f"{identifier}: no snapshot created"
        assert _summary_properties(table)[DATA_BUILD_ID_PROPERTY] == build_id


def test_stamp_is_not_a_table_property(catalog):
    build_id = new_build_id()

    stamp(MARTS[:1], build_id, catalog=catalog)

    table = catalog.load_table(MARTS[0])
    assert DATA_BUILD_ID_PROPERTY not in table.metadata.properties
    assert _summary_properties(table)[DATA_BUILD_ID_PROPERTY] == build_id


def test_stamp_applies_the_same_build_id_to_every_table(catalog):
    build_id = new_build_id()

    stamp(MARTS, build_id, catalog=catalog)

    stamped = {catalog.load_table(i).current_snapshot().summary[DATA_BUILD_ID_PROPERTY] for i in MARTS}
    assert stamped == {build_id}


def test_successive_stamps_accumulate_in_snapshot_history(catalog):
    first = new_build_id(dt.datetime(2026, 7, 26, 3, 0, 0, tzinfo=dt.timezone.utc))
    second = new_build_id(dt.datetime(2026, 7, 27, 3, 0, 0, tzinfo=dt.timezone.utc))

    stamp(MARTS, first, catalog=catalog)
    stamp(MARTS, second, catalog=catalog)

    for identifier in MARTS:
        table = catalog.load_table(identifier)
        assert _build_ids_in_history(table) == [first, second]
        assert _summary_properties(table)[DATA_BUILD_ID_PROPERTY] == second


def test_engine_can_anchor_to_the_newest_common_build_when_a_curated_lags(catalog):
    older = new_build_id(dt.datetime(2026, 7, 26, 3, 0, 0, tzinfo=dt.timezone.utc))
    newer = new_build_id(dt.datetime(2026, 7, 27, 3, 0, 0, tzinfo=dt.timezone.utc))

    stamp(MARTS, older, catalog=catalog)
    stamp(["curated.curated_fields_price_daily"], newer, catalog=catalog)

    def snapshot_with_property(table: Table, value: str):
        for snapshot in table.metadata.snapshots:
            if snapshot.summary.additional_properties.get(DATA_BUILD_ID_PROPERTY) == value:
                return snapshot.snapshot_id
        return None

    tables = {i: catalog.load_table(i) for i in MARTS}
    common = set.intersection(*(set(_build_ids_in_history(t)) for t in tables.values()))
    assert common == {older}, "the lagging curated table must narrow the common set to the older build"

    latest_common = max(common)
    assert latest_common == older
    pinned = {i: snapshot_with_property(t, latest_common) for i, t in tables.items()}
    assert all(snapshot_id is not None for snapshot_id in pinned.values())
    assert pinned["curated.curated_fields_price_daily"] != tables["curated.curated_fields_price_daily"].current_snapshot().snapshot_id


def test_stamp_does_not_change_table_contents(catalog):
    identifier = MARTS[0]
    stamp([identifier], new_build_id(), catalog=catalog)
    before = catalog.load_table(identifier).current_snapshot()

    stamp([identifier], new_build_id(), catalog=catalog)
    after = catalog.load_table(identifier).current_snapshot()

    assert after.snapshot_id != before.snapshot_id
    assert after.parent_snapshot_id == before.snapshot_id
    for counter in ("total-data-files", "total-records", "total-delete-files"):
        assert after.summary[counter] == before.summary[counter]


def test_stamp_uses_a_real_pyiceberg_api(catalog):
    from pyiceberg.table import Transaction

    assert not hasattr(Transaction, "set_snapshot_summary_property")
    assert hasattr(Transaction, "update_snapshot")


def test_stamp_carries_the_raw_watermark(catalog):
    from pipelines.modeling.stamp_build_id import RAW_APPLIED_THROUGH_PROPERTY, RAW_RUN_DATE_PROPERTY

    stamp(MARTS, "2026-10-21T10-00-00Z", catalog=catalog,
          extra={RAW_APPLIED_THROUGH_PROPERTY: "2026-10-21T09:30:00+00:00", RAW_RUN_DATE_PROPERTY: "2026-10-21"})
    props = _summary_properties(catalog.load_table(MARTS[0]))
    assert props[DATA_BUILD_ID_PROPERTY] == "2026-10-21T10-00-00Z"
    assert props[RAW_APPLIED_THROUGH_PROPERTY] == "2026-10-21T09:30:00+00:00"
    assert props[RAW_RUN_DATE_PROPERTY] == "2026-10-21"


def test_extra_cannot_override_the_build_id(catalog):
    with pytest.raises(ValueError):
        stamp(MARTS, "2026-10-21T10-00-00Z", catalog=catalog, extra={DATA_BUILD_ID_PROPERTY: "x"})

