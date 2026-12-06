from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from pipelines.landing.envelope import build_object_key
from pipelines.landing.fetchers.base import FetchContext, land_csv
from pipelines.landing.files import build_file_key, mode_prefix, put_json, read_json
from pipelines.landing.run_batch import parse_args, write_plain_success_marker


def test_mode_prefix_with_explicit_slot() -> None:
    prefix = mode_prefix("landing", "fred", "series_observations", "2026-10-17", "incremental", slot_id="fred_0815")
    assert prefix == "landing/fred/series_observations/dt=2026-10-17/slot=fred_0815/incremental/"


def test_mode_prefix_backward_compatibility_without_slot() -> None:
    prefix = mode_prefix("landing", "sharadar", "stocks", "2026-10-17", "incremental")
    assert prefix == "landing/sharadar/stocks/dt=2026-10-17/incremental/"


def test_build_file_key_with_slot() -> None:
    key = build_file_key("landing", "sharadar", "stocks", "2026-10-17", "incremental", "page-00000.csv", slot_id="sharadar_1745")
    assert key == "landing/sharadar/stocks/dt=2026-10-17/slot=sharadar_1745/incremental/page-00000.csv"


def test_build_object_key_with_slot_template() -> None:
    landing_defaults = {
        "prefix": "landing",
        "object_template": "{prefix}/{source}/{endpoint}/dt={run_date}/slot={slot_id}/{partition_key}.json",
    }
    key = build_object_key(
        landing_defaults=landing_defaults,
        source_name="fred",
        endpoint_name="series_observations",
        run_date="2026-10-17",
        partition_key="SOFR",
        slot_id="fred_0815",
    )
    assert key == "landing/fred/series_observations/dt=2026-10-17/slot=fred_0815/SOFR.json"


def test_write_plain_success_marker_contains_slot_scope_pulled_at(tmp_path) -> None:
    root = str(tmp_path)
    pulled_ts = "2026-10-17T08:15:00+00:00"
    write_plain_success_marker(
        write_target="local",
        landing_root=root,
        bucket="lakehouse",
        prefix="landing",
        source="fred",
        endpoint="series_observations",
        run_date="2026-10-17",
        mode="incremental",
        series_count=0,
        window_floor="2026-09-17",
        slot_id="fred_0815",
        scope_keys=["SOFR"],
        pulled_at=pulled_ts,
    )
    expected_path = tmp_path / "landing" / "fred" / "series_observations" / "dt=2026-10-17" / "slot=fred_0815" / "_SUCCESS.json"
    assert expected_path.is_file()
    marker = json.loads(expected_path.read_text(encoding="utf-8"))
    assert marker["slot_id"] == "fred_0815"
    assert marker["scope_keys"] == ["SOFR"]
    assert marker["pulled_at"] == pulled_ts
    assert marker["series_count"] == 0
    assert marker["finished_at"] is not None


def test_land_csv_with_slot_in_context(tmp_path) -> None:
    root = str(tmp_path)
    csv_file = tmp_path / "input.csv"
    csv_file.write_text("ticker,raw_close\nAAPL,100.0\n", encoding="utf-8")

    ctx = FetchContext(
        source_name="sharadar",
        endpoint_name="stocks",
        source_config={"base_url": "https://api.example", "auth": {}},
        endpoint={"path": "/stocks"},
        request_defaults={},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date="2026-10-17",
        mode="incremental",
        write_target="local",
        landing_root=root,
        slot_id="sharadar_1745",
    )
    landed = land_csv(
        ctx=ctx,
        local_csv=str(csv_file),
        part="page-00000",
        safe_url="https://api.example/stocks",
        safe_params={"format": "csv"},
        response_status=200,
    )
    assert "slot=sharadar_1745" in landed.key
    assert (tmp_path / landed.key).is_file()


def test_write_plain_success_marker_manual_does_not_duplicate_to_root(tmp_path) -> None:
    root = str(tmp_path)
    write_plain_success_marker(
        write_target="local",
        landing_root=root,
        bucket="lakehouse",
        prefix="landing",
        source="fred",
        endpoint="series_observations",
        run_date="2026-10-17",
        mode="incremental",
        series_count=1,
        window_floor="2026-09-17",
        slot_id="manual",
        scope_keys=["SOFR"],
        pulled_at="2026-10-17T08:15:00+00:00",
    )
    slotted_path = tmp_path / "landing" / "fred" / "series_observations" / "dt=2026-10-17" / "slot=manual" / "_SUCCESS.json"
    root_path = tmp_path / "landing" / "fred" / "series_observations" / "dt=2026-10-17" / "_SUCCESS.json"
    assert slotted_path.is_file(), "Marker phải tồn tại dưới slot=manual"
    assert not root_path.exists(), "Không được ghi đúp marker ra gốc dt=2026-10-17/"
