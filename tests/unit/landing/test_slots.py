from __future__ import annotations

import csv
from datetime import time
from pathlib import Path
import pytest

from pipelines.landing.fetchers.base import FetchContext, FetchError
import pipelines.landing.fetchers.symbol_bars as symbol_bars
from pipelines.landing.slots import Slot, build_slots


def test_build_slots_real_config_matches_spec_3_1() -> None:
    slots = build_slots()
    assert len(slots) == 10, f"Kỳ vọng 10 slots, thực tế: {len(slots)}"

    actual_times = [s.run_time_et.strftime("%H:%M") for s in slots]
    expected_times = [
        "00:30", "02:15", "04:15", "08:15", "08:45", "09:52",
        "11:41", "16:30", "20:18", "23:45"
    ]
    assert actual_times == expected_times, f"{actual_times} != {expected_times}"

    actual_hour_min = {s.run_time_et.strftime("%H:%M") for s in slots}
    spec_hour_min = {
        "23:45", "20:18", "00:30", "02:15", "04:15",
        "08:15", "08:45", "09:52", "11:41", "16:30"
    }
    assert actual_hour_min == spec_hour_min

    by_id = {s.slot_id: s for s in slots}
    assert "alpaca_0030" in by_id
    assert "sharadar_0215" in by_id
    assert "sharadar_0415" in by_id
    assert "fred_0815" in by_id
    assert "fred_0845" in by_id
    assert "fred_0952" in by_id
    assert "fred_1141" in by_id
    assert "fred_1630" in by_id
    assert "sharadar_1745" in by_id
    assert "sharadar_1915" not in by_id
    assert "fred_2018" in by_id


def test_slot_0030_runs_tuesday_through_saturday() -> None:
    slots = build_slots()
    by_id = {s.slot_id: s for s in slots}

    alpaca_0030 = by_id["alpaca_0030"]
    assert alpaca_0030.weekdays == (2, 3, 4, 5, 6), f"alpaca_0030 weekdays: {alpaca_0030.weekdays}"

    sharadar_0215 = by_id["sharadar_0215"]
    assert sharadar_0215.weekdays == (2, 3, 4, 5, 6), f"sharadar_0215 weekdays: {sharadar_0215.weekdays}"

    sharadar_0415 = by_id["sharadar_0415"]
    assert sharadar_0415.weekdays == (2, 3, 4, 5, 6), f"sharadar_0415 weekdays: {sharadar_0415.weekdays}"


def test_other_slots_run_monday_through_friday() -> None:
    slots = build_slots()
    by_id = {s.slot_id: s for s in slots}

    weekday_slots = [
        "fred_0815", "fred_0845", "fred_0952", "fred_1141",
        "fred_1630", "sharadar_1745", "fred_2018"
    ]
    for slot_id in weekday_slots:
        assert by_id[slot_id].weekdays == (1, 2, 3, 4, 5), f"{slot_id} weekdays: {by_id[slot_id].weekdays}"


def test_fred_duplicate_series_across_two_slots_raises_value_error() -> None:
    macro_rows = [
        {"series_id": "DUP_SERIES", "publication_time_et": "08:00"},
        {"series_id": "DUP_SERIES", "publication_time_et": "16:15"},
    ]
    with pytest.raises(ValueError, match="trùng hai slot"):
        build_slots(sources_cfg={"sources": {}}, macro_seed_rows=macro_rows)


def test_non_daily_and_revisable_series_still_have_slots() -> None:
    slots = build_slots()
    by_id = {s.slot_id: s for s in slots}

    assert "DTWEXBGS" in by_id["fred_1630"].series

    fred_0845_series = set(by_id["fred_0845"].series)
    assert "ICSA" in fred_0845_series
    assert "CPIAUCSL" in fred_0845_series
    assert "CPILFESL" in fred_0845_series
    assert "GDP" in fred_0845_series
    assert "A191RL1Q225SBEA" in fred_0845_series


def test_sharadar_1745_endpoints() -> None:
    slots = build_slots()
    by_id = {s.slot_id: s for s in slots}
    assert by_id["sharadar_1745"].endpoints == ("actions", "daily", "events", "fundamentals", "funds", "sp500", "stocks", "tickers")


def test_sharadar_1745_pull_time_and_slot_id() -> None:
    slots = build_slots()
    by_id = {s.slot_id: s for s in slots}
    assert "sharadar_1745" in by_id
    slot = by_id["sharadar_1745"]
    assert slot.run_time_et == time(23, 45)
    assert slot.slot_id == "sharadar_1745"
    assert slot.endpoints == ("actions", "daily", "events", "fundamentals", "funds", "sp500", "stocks", "tickers")


def test_build_slots_conflicting_slot_ids_raises_value_error() -> None:
    fake_sources = {
        "sharadar": {
            "endpoints": {
                "stocks": {
                    "enabled": True,
                    "publication": {"time_et": "17:30"},
                    "pull": {"time_et": "23:45", "slot_id": "sharadar_1745"},
                },
                "tickers": {
                    "enabled": True,
                    "publication": {"time_et": "17:30"},
                    "pull": {"time_et": "23:45", "slot_id": "sharadar_conflict"},
                },
            }
        }
    }
    with pytest.raises(ValueError, match="có slot_id khác nhau"):
        build_slots(sources_cfg={"sources": fake_sources}, macro_seed_rows=[])


def test_sharadar_1915_endpoints_merged_into_1745() -> None:
    slots = build_slots()
    by_id = {s.slot_id: s for s in slots}
    assert "sharadar_1915" not in by_id


def test_load_candidate_symbols_reads_tickers_of_previous_session(tmp_path: Path) -> None:
    root = tmp_path / "lakehouse_landing"
    root.mkdir(parents=True, exist_ok=True)

    session_d = "2026-10-19"
    tickers_dir = root / "landing" / "sharadar" / "tickers" / f"dt={session_d}" / "slot=sharadar_1745"
    tickers_dir.mkdir(parents=True, exist_ok=True)
    csv_file = tickers_dir / "tickers.csv"
    csv_file.write_text(
        "table,ticker,relatedtickers\n"
        "SEP,AAPL,\n"
        "SEP,MSFT,MSFT1\n"
        "SF1,IGNORED,\n",
        encoding="utf-8",
    )

    ctx = FetchContext(
        source_name="alpaca",
        endpoint_name="daily_bars",
        source_config={},
        endpoint={"symbols": {"from_source": "sharadar", "from_endpoint": "tickers"}},
        request_defaults={},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date="2026-10-20",
        mode="incremental",
        write_target="local",
        landing_root=str(root),
    )

    symbols = symbol_bars.load_candidate_symbols(ctx)
    assert symbols == ["AAPL", "MSFT"]


def test_load_candidate_symbols_backfill_reads_tickers_of_same_run(tmp_path: Path) -> None:
    root = tmp_path / "lakehouse_landing"
    tickers_dir = root / "landing" / "sharadar" / "tickers" / "dt=2026-10-30" / "slot=manual" / "backfill"
    tickers_dir.mkdir(parents=True)
    (tickers_dir / "tickers.csv").write_text("table,ticker,relatedtickers\nSEP,AAPL,\nSF1,IGNORED,\n", encoding="utf-8")

    ctx = FetchContext(
        source_name="alpaca",
        endpoint_name="daily_bars",
        source_config={},
        endpoint={"symbols": {"from_source": "sharadar", "from_endpoint": "tickers"}},
        request_defaults={},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date="2026-10-30",
        mode="backfill",
        write_target="local",
        landing_root=str(root),
        cursor=None,
        wait=lambda: None,
    )

    assert symbol_bars.load_candidate_symbols(ctx) == ["AAPL"]


def test_load_candidate_symbols_missing_tickers_of_session_d_raises_fetch_error(tmp_path: Path) -> None:
    root = tmp_path / "lakehouse_landing"
    root.mkdir(parents=True, exist_ok=True)

    other_dir = root / "landing" / "sharadar" / "tickers" / "dt=2026-10-18" / "slot=sharadar_1745"
    other_dir.mkdir(parents=True, exist_ok=True)
    (other_dir / "tickers.csv").write_text("table,ticker\nSEP,OLD\n", encoding="utf-8")

    ctx = FetchContext(
        source_name="alpaca",
        endpoint_name="daily_bars",
        source_config={},
        endpoint={"symbols": {"from_source": "sharadar", "from_endpoint": "tickers"}},
        request_defaults={},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date="2026-10-20",
        mode="incremental",
        write_target="local",
        landing_root=str(root),
    )

    with pytest.raises(FetchError, match="không tìm thấy file tickers CSV cho phiên 2026-10-19"):
        symbol_bars.load_candidate_symbols(ctx)


def test_slots_yaml_in_sync() -> None:
    import yaml
    from pipelines.landing.slots import DEFAULT_SLOTS_YAML_PATH, load_slots_from_yaml, slot_to_dict

    assert DEFAULT_SLOTS_YAML_PATH.is_file(), (
        f"File {DEFAULT_SLOTS_YAML_PATH} chưa được tạo. "
        "Chạy: python -m pipelines.landing.slots --write configs/airflow/slots.yaml"
    )

    real_slots = build_slots()
    yaml_slots = load_slots_from_yaml(DEFAULT_SLOTS_YAML_PATH)

    assert real_slots == yaml_slots, (
        f"configs/airflow/slots.yaml lệch với cấu hình thật!\n"
        f"Chạy lệnh sau để đồng bộ:\n"
        f"python -m pipelines.landing.slots --write configs/airflow/slots.yaml"
    )

    raw_yaml = yaml.safe_load(DEFAULT_SLOTS_YAML_PATH.read_text(encoding="utf-8"))
    expected_dicts = [slot_to_dict(s) for s in real_slots]
    assert raw_yaml == expected_dicts, (
        f"configs/airflow/slots.yaml lệch với cấu hình thật!\n"
        f"Chạy lệnh sau để đồng bộ:\n"
        f"python -m pipelines.landing.slots --write configs/airflow/slots.yaml"
    )
