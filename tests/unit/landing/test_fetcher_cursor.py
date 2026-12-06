import pytest

from pipelines.landing.fetchers.cursor import (
    NoCursorError,
    load_success_markers,
    previous_run_date,
    window_floor,
)
from pipelines.landing.files import build_file_key, put_json


def test_uses_the_latest_earlier_run_date() -> None:
    markers = {
        "2026-10-01": [{"mode": "incremental"}],
        "2026-10-03": [{"mode": "incremental"}],
    }

    assert previous_run_date(markers, "2026-10-05") == "2026-10-03"


def test_ignores_the_run_date_being_run() -> None:
    markers = {
        "2026-10-04": [{"mode": "incremental"}],
        "2026-10-05": [{"mode": "incremental"}],
    }

    assert previous_run_date(markers, "2026-10-05") == "2026-10-04"


def test_ignores_later_run_dates() -> None:
    markers = {
        "2026-10-04": [{"mode": "incremental"}],
        "2026-10-09": [{"mode": "incremental"}],
    }

    assert previous_run_date(markers, "2026-10-05") == "2026-10-04"


def test_no_earlier_success_returns_none() -> None:
    assert previous_run_date({"2026-10-05": [{"mode": "incremental"}]}, "2026-10-05") is None
    assert previous_run_date({}, "2026-10-05") is None


def test_window_floor_steps_back_whole_days() -> None:
    assert window_floor("2026-10-01", 1) == "2026-09-30"
    assert window_floor("2026-03-01", 30) == "2026-01-30"
    assert window_floor("2026-10-01", 0) == "2026-10-01"


def test_load_success_markers_only_sees_success_files(tmp_path) -> None:
    root = str(tmp_path)
    put_json("local", root, "b", build_file_key("landing", "sharadar", "stocks", "2026-10-04", "incremental", "_SUCCESS.json"), {"window_floor": "2026-10-04", "mode": "incremental"})
    put_json("local", root, "b", build_file_key("landing", "sharadar", "stocks", "2026-10-04", "backfill", "_SUCCESS.json"), {"window_floor": None, "mode": "backfill"})
    put_json("local", root, "b", build_file_key("landing", "sharadar", "stocks", "2026-10-05", "incremental", "page-00000.meta.json"), {"row_count": 1})
    put_json("local", root, "b", build_file_key("landing", "sharadar", "daily", "2026-10-04", "incremental", "_SUCCESS.json"), {"window_floor": "2099-01-01", "mode": "incremental"})

    markers = load_success_markers("local", root, "b", "landing", "sharadar", "stocks")

    assert set(markers) == {"2026-10-04"}
    assert sorted(marker["mode"] for marker in markers["2026-10-04"]) == ["backfill", "incremental"]


def test_same_day_backfill_is_cursor() -> None:
    markers = {"2026-10-30": [{"mode": "backfill", "slot_id": "manual"}]}
    assert (
        previous_run_date(
            markers,
            "2026-10-30",
            slot_id="sharadar_1745",
            exclude=("2026-10-30", "incremental", "sharadar_1745"),
        )
        == "2026-10-30"
    )


def test_same_day_incremental_other_slot_not_cursor() -> None:
    markers = {
        "2026-10-25": [{"mode": "incremental", "slot_id": "manual"}],
        "2026-10-30": [{"mode": "incremental", "slot_id": "manual"}],
    }
    assert previous_run_date(markers, "2026-10-30", slot_id="sharadar_1745") == "2026-10-25"


def test_rerun_excludes_own_dir() -> None:
    markers = {
        "2026-10-25": [{"mode": "incremental", "slot_id": "sharadar_1745"}],
        "2026-10-30": [{"mode": "backfill", "slot_id": "sharadar_1745"}],
    }
    assert (
        previous_run_date(
            markers,
            "2026-10-30",
            exclude=("2026-10-30", "backfill", "sharadar_1745"),
        )
        == "2026-10-25"
    )


def test_slot_label_ignored_for_cursor() -> None:
    markers = {"2026-10-25": [{"mode": "incremental", "slot_id": "manual"}]}
    assert previous_run_date(markers, "2026-10-30", slot_id="sharadar_1745") == "2026-10-25"


def test_scope_still_filters() -> None:
    markers = {
        "2026-10-27": [{"mode": "incremental", "scope_keys": []}],
        "2026-10-29": [{"mode": "incremental", "scope_keys": ["GDP"]}],
    }
    assert previous_run_date(markers, "2026-10-30", scope_keys=["CPI"]) == "2026-10-27"

