from datetime import date
from pathlib import Path
import pytest

from pipelines.raw.scd2.resolve_cutoff import (
    dependent_tables,
    load_slot_descriptors,
    resolve_cutoff,
    unit_cutoff,
)
from pipelines.raw.scd2.units import Delivery

D = date.fromisoformat


def test_resolve_cutoff_known_slots():
    slots = load_slot_descriptors()

    assert resolve_cutoff(D("2026-10-30"), "sharadar_1745", slots) == D("2026-10-30")

    assert resolve_cutoff(D("2026-10-31"), "sharadar_0215", slots) == D("2026-10-30")

    assert resolve_cutoff(D("2026-10-31"), "sharadar_0415", slots) == D("2026-10-30")

    assert resolve_cutoff(D("2026-10-30"), "manual", slots) == D("2026-10-30")

    assert resolve_cutoff(D("2026-10-30"), "manual") == D("2026-10-30")
    assert resolve_cutoff(D("2026-10-31"), "sharadar_0215") == D("2026-10-30")


def test_resolve_cutoff_invalid_slot_raises():
    slots = load_slot_descriptors()

    with pytest.raises(ValueError):
        resolve_cutoff(D("2026-10-31"), "fred_0815", slots)

    with pytest.raises(ValueError):
        resolve_cutoff(D("2026-10-31"), "unknown_slot", slots)


def test_unit_cutoff_max_of_deliveries():
    slots = load_slot_descriptors()

    d_manual = Delivery.from_marker(
        {"run_date": "2026-10-30", "slot_id": "manual", "mode": "backfill"}, "p1"
    )
    d_0215 = Delivery.from_marker(
        {"run_date": "2026-10-30", "slot_id": "sharadar_0215", "mode": "incremental"}, "p2"
    )

    assert unit_cutoff([d_manual, d_0215], slots) == D("2026-10-30")


def test_dependent_tables_scans_contracts():
    contracts_dir = Path("contracts/raw")
    tables = dependent_tables(contracts_dir)
    expected = [
        "raw_sharadar_actions",
        "raw_sharadar_daily",
        "raw_sharadar_events",
        "raw_sharadar_fundamentals",
        "raw_sharadar_funds",
        "raw_sharadar_holdings_ticker",
        "raw_sharadar_insiders",
        "raw_sharadar_sp500",
        "raw_sharadar_stocks",
    ]
    assert tables == expected
