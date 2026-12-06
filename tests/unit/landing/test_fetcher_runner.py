import json
from pathlib import Path

import pytest

import pipelines.landing.fetchers.runner as runner
from pipelines.landing.fetchers.base import FetchError, LandedFile
from pipelines.landing.fetchers.cursor import NoCursorError
from pipelines.landing.files import build_file_key, list_keys, mode_prefix, put_json

CONFIG = {
    "defaults": {
        "request": {"timeout_seconds": 5, "max_retries": 0},
        "landing": {"bucket": "lakehouse", "prefix": "landing"},
    },
    "sources": {
        "sharadar": {
            "base_url": "https://api.example/v1.0",
            "auth": {},
            "endpoints": {
                "stocks": {
                    "path": "/data/stocks",
                    "enabled": True,
                    "landing": {"format": "csv"},
                    "modes": {
                        "backfill": {"scope": "bulk_file", "params": {"years": 10}},
                        "incremental": {
                            "scope": "filtered_pages",
                            "params": {"format": "csv", "limit": 10000},
                            "window": {"param": "date.gte", "origin_column": "date", "settle_window_days": 10},
                            "page": {"sort_column": "ticker"},
                        },
                    },
                },
                "tickers": {
                    "path": "/data/tickers",
                    "enabled": True,
                    "landing": {"format": "csv"},
                    "modes": {
                        "backfill": {"scope": "bulk_file", "params": {"years": 10}},
                        "incremental": {"scope": "bulk_file", "params": {"years": 10}},
                    },
                },
            },
        }
    },
}


def install_fetcher(monkeypatch, scope: str, files: list[LandedFile] | Exception, seen: list):
    def _fetch(ctx):
        seen.append(ctx)
        if isinstance(files, Exception):
            raise files
        return files

    monkeypatch.setitem(runner.FETCHERS, scope, _fetch)


def capture_fetch(monkeypatch) -> list:
    seen: list = []
    install_fetcher(monkeypatch, "filtered_pages", [landed("page-00000.csv", 4)], seen)
    return seen


def landed(name: str, rows: int) -> LandedFile:
    return LandedFile(key=f"k/{name}", path=f"p/{name}", row_count=rows, content_bytes=rows * 10)


def success(root: str, endpoint: str, run_date: str, mode: str) -> dict:
    key = build_file_key("landing", "sharadar", endpoint, run_date, mode, "_SUCCESS.json")
    return json.loads((Path(root) / key).read_text())


def seed_success(root: str, run_date: str, mode: str, window_floor: str | None = None) -> None:
    put_json(
        "local", root, "lakehouse",
        build_file_key("landing", "sharadar", "stocks", run_date, mode, "_SUCCESS.json"),
        {"mode": mode, "window_floor": window_floor},
    )


def run(tmp_path, endpoint="stocks", mode="incremental", run_date="2026-10-05"):
    return runner.run_mode_endpoint(
        config=CONFIG, source_name="sharadar", endpoint_name=endpoint, mode=mode, run_date=run_date,
        write_target="local", landing_root=str(tmp_path),
    )


def test_backfill_writes_a_success_marker_with_totals(tmp_path, monkeypatch) -> None:
    seen: list = []
    install_fetcher(monkeypatch, "bulk_file", [landed("a.csv", 3), landed("b.csv", 2)], seen)

    marker, files = run(tmp_path, mode="backfill")

    assert (marker["file_count"], marker["row_count"], marker["window_floor"]) == (2, 5, None)
    assert success(str(tmp_path), "stocks", "2026-10-05", "backfill") == marker
    assert len(files) == 2
    assert seen[0].cursor is None
    assert seen[0].endpoint["scope"] == "bulk_file"


def test_incremental_floor_is_previous_run_minus_window(tmp_path, monkeypatch) -> None:
    seed_success(str(tmp_path), "2026-10-20", "backfill", None)
    seen = capture_fetch(monkeypatch)
    marker, _ = run(tmp_path, run_date="2026-10-21")
    assert seen[0].cursor == "2026-10-10"
    assert marker["window_floor"] == "2026-10-10"
    assert "max_cursor" not in marker


def test_ten_day_outage_is_covered_by_the_next_run(tmp_path, monkeypatch) -> None:
    seed_success(str(tmp_path), "2026-10-20", "incremental", None)
    seen = capture_fetch(monkeypatch)
    run(tmp_path, run_date="2026-10-31")
    assert seen[0].cursor == "2026-10-10"


def test_rerun_on_the_same_day_reuses_the_cursor_and_replaces_the_old_objects(tmp_path, monkeypatch) -> None:
    root = str(tmp_path)
    seed_success(root, "2026-10-04", "incremental", "2026-09-24")
    seed_success(root, "2026-10-05", "incremental", "2026-09-25")
    stale = build_file_key("landing", "sharadar", "stocks", "2026-10-05", "incremental", "page-00007.csv")
    (Path(root) / stale).write_text("old", encoding="utf-8")
    seen: list = []
    install_fetcher(monkeypatch, "filtered_pages", [landed("page-00000.csv", 1)], seen)

    run(tmp_path)

    assert seen[0].cursor == "2026-09-24"
    assert list_keys("local", root, "lakehouse", mode_prefix("landing", "sharadar", "stocks", "2026-10-05", "incremental")) == [
        build_file_key("landing", "sharadar", "stocks", "2026-10-05", "incremental", "_SUCCESS.json")
    ]


def test_rerun_of_incremental_does_not_touch_the_backfill_of_the_same_day(tmp_path, monkeypatch) -> None:
    root = str(tmp_path)
    seed_success(root, "2026-10-04", "incremental", "2026-09-24")
    seed_success(root, "2026-10-05", "backfill", None)
    install_fetcher(monkeypatch, "filtered_pages", [landed("page-00000.csv", 0)], [])

    run(tmp_path)

    assert (Path(root) / build_file_key("landing", "sharadar", "stocks", "2026-10-05", "backfill", "_SUCCESS.json")).is_file()


def test_no_previous_success_fails_and_writes_no_marker(tmp_path, monkeypatch) -> None:
    install_fetcher(monkeypatch, "filtered_pages", [landed("page-00000.csv", 1)], [])

    with pytest.raises(NoCursorError):
        run(tmp_path)

    assert list_keys("local", str(tmp_path), "lakehouse", "landing/") == []


def test_a_failing_fetcher_leaves_no_success_marker(tmp_path, monkeypatch) -> None:
    root = str(tmp_path)
    seed_success(root, "2026-10-04", "incremental", "2026-09-24")
    install_fetcher(monkeypatch, "filtered_pages", FetchError("HTTP 500"), [])

    with pytest.raises(FetchError):
        run(tmp_path)

    assert not (Path(root) / build_file_key("landing", "sharadar", "stocks", "2026-10-05", "incremental", "_SUCCESS.json")).exists()


def test_incremental_bulk_endpoint_needs_no_cursor(tmp_path, monkeypatch) -> None:
    seen: list = []
    install_fetcher(monkeypatch, "bulk_file", [landed("tickers.csv", 9)], seen)

    marker, _ = run(tmp_path, endpoint="tickers")

    assert seen[0].cursor is None
    assert (marker["row_count"], marker["window_floor"]) == (9, None)


def test_an_endpoint_without_modes_is_rejected(tmp_path) -> None:
    config = {**CONFIG, "sources": {"fred": {"base_url": "x", "endpoints": {"obs": {"path": "/p", "scope": "macro_series", "params": {}}}}}}

    with pytest.raises(ValueError, match="no `modes`"):
        runner.run_mode_endpoint(
            config=config, source_name="fred", endpoint_name="obs", mode="incremental",
            run_date="2026-10-05", write_target="local", landing_root=str(tmp_path),
        )
