from datetime import date

from pipelines.raw.scd2.rules import (
    AppliedRun,
    acceptance_floor,
    combine_modes,
    delivery_floor,
    order_runs,
    previous_run,
)
from pipelines.raw.scd2.units import Delivery

D = date.fromisoformat


def test_order_runs_by_run_date():
    assert order_runs(["2026-10-07", "2026-10-06", "2026-10-08"]) == ["2026-10-06", "2026-10-07", "2026-10-08"]
    assert order_runs([("2026-10-07", "incremental"), ("2026-10-07", "backfill"), ("2026-10-06", "incremental")]) == [
        ("2026-10-06", "incremental"), ("2026-10-07", "backfill"), ("2026-10-07", "incremental")]


def test_first_run_of_an_endpoint_accepts_everything():
    assert acceptance_floor([], D("2026-10-20"), "incremental", 10) is None


def test_floor_is_previous_run_minus_window():
    applied = [AppliedRun(D("2026-10-20"), "backfill")]
    assert acceptance_floor(applied, D("2026-10-21"), "incremental", 10) == D("2026-10-10")


def test_same_day_backfill_is_not_the_previous_run_of_its_incremental():
    applied = [AppliedRun(D("2026-10-06"), "incremental"), AppliedRun(D("2026-10-07"), "backfill")]
    assert previous_run(applied, D("2026-10-07")) == D("2026-10-06")


def test_backfill_accepts_everything():
    applied = [AppliedRun(D("2026-10-20"), "backfill")]
    assert acceptance_floor(applied, D("2026-10-25"), "backfill", 10) is None


def test_reference_table_without_window_accepts_everything():
    applied = [AppliedRun(D("2026-10-20"), "backfill")]
    assert acceptance_floor(applied, D("2026-10-21"), "incremental", None) is None


def test_combine_modes():
    assert combine_modes(["backfill", "incremental"]) == "backfill+incremental"
    assert combine_modes(["incremental", "backfill"]) == "backfill+incremental"


def test_previous_run_ignores_slot():
    applied = [
        AppliedRun(D("2026-10-20"), "incremental", slot_id="manual"),
        AppliedRun(D("2026-10-21"), "incremental", slot_id="sharadar_1745"),
    ]
    assert previous_run(applied, D("2026-10-22")) == D("2026-10-21")
    assert previous_run(applied, D("2026-10-21")) == D("2026-10-20")


def test_previous_run_keeps_scope_filter():
    applied = [
        AppliedRun(D("2026-10-18"), "incremental", scope_keys=("GDP",)),
        AppliedRun(D("2026-10-20"), "incremental", scope_keys=("CPI",)),
    ]
    assert previous_run(applied, D("2026-10-22"), scope_keys=["GDP"]) == D("2026-10-18")
    assert previous_run(applied, D("2026-10-22"), scope_keys=["CPI"]) == D("2026-10-20")
    applied_with_all = applied + [AppliedRun(D("2026-10-21"), "backfill", scope_keys=())]
    assert previous_run(applied_with_all, D("2026-10-22"), scope_keys=["GDP"]) == D("2026-10-21")


def test_delivery_floor_uses_marker_window_floor():
    d = Delivery(
        run_date=D("2026-10-25"),
        slot_id="sharadar_1745",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=D("2026-10-20"),
        path="landing/sharadar/sep/dt=2026-10-25/slot=sharadar_1745/_SUCCESS.json",
    )
    assert delivery_floor(d, applied=[], settle_window_days=10) == D("2026-10-20")


def test_delivery_floor_backfill_none():
    d_bf = Delivery(
        run_date=D("2026-10-25"),
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=D("2026-10-20"),
        path="landing/sharadar/sep/dt=2026-10-25/slot=manual/_SUCCESS.json",
    )
    assert delivery_floor(d_bf, applied=[], settle_window_days=10) is None

    d_corr = Delivery(
        run_date=D("2026-10-25"),
        slot_id="manual",
        mode="correction",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=D("2026-10-20"),
        path="landing/sharadar/sep/dt=2026-10-25/slot=manual/_SUCCESS.json",
    )
    assert delivery_floor(d_corr, applied=[], settle_window_days=10) is None

    d_incr_no_wf = Delivery(
        run_date=D("2026-10-25"),
        slot_id="manual",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="landing/sharadar/sep/dt=2026-10-25/slot=manual/_SUCCESS.json",
    )
    applied = [AppliedRun(D("2026-10-20"), "backfill")]
    assert delivery_floor(d_incr_no_wf, applied=applied, settle_window_days=5) == D("2026-10-15")

