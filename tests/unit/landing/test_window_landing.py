from pathlib import Path

import pytest
import yaml

from pipelines.landing.config import Window, get_endpoint_config, get_window, resolve_endpoint

CONFIG = yaml.safe_load(Path("configs/sources/data_sources.yaml").read_text(encoding="utf-8"))

EXPECTED = {
    ("sharadar", "stocks"): Window("date.gte", "date", 10),
    ("sharadar", "funds"): Window("date.gte", "date", 10),
    ("sharadar", "daily"): Window("date.gte", "date", 10),
    ("sharadar", "fundamentals"): Window("date.gte", "date", 30),
    ("sharadar", "actions"): Window("date.gte", "date", 10),
    ("sharadar", "events"): Window("date.gte", "date", 10),
    ("sharadar", "sp500"): Window("date.gte", "date", 10),
    ("sharadar", "insiders"): Window("date.gte", "date", 30),
    ("sharadar", "holdings_ticker"): Window("date.gte", "date", 75),
    ("alpaca", "daily_bars"): Window("start", "date", 10),
    ("fred", "series_observations"): Window("realtime_start", "realtime_start", 30, request_floor="full_history"),
}


@pytest.mark.parametrize(("source", "endpoint"), sorted(EXPECTED))
def test_every_fact_endpoint_declares_its_window(source, endpoint):
    endpoint_config = get_endpoint_config(CONFIG, source, endpoint)
    mode = "incremental"
    resolved = resolve_endpoint(endpoint_config, mode)
    assert get_window(resolved, mode) == EXPECTED[(source, endpoint)]


def test_tickers_is_a_full_snapshot_without_window():
    resolved = resolve_endpoint(get_endpoint_config(CONFIG, "sharadar", "tickers"), "incremental")
    assert get_window(resolved, "incremental") is None


def test_backfill_has_no_window():
    resolved = resolve_endpoint(get_endpoint_config(CONFIG, "sharadar", "stocks"), "backfill")
    assert get_window(resolved, "backfill") is None


def test_no_endpoint_keeps_the_lastupdated_filter():
    text = Path("configs/sources/data_sources.yaml").read_text(encoding="utf-8")
    assert "lastupdated.gte" not in text
    assert "cursor_column" not in text
    assert "overlap_days" not in text
    assert "lookback_days" not in text


from pipelines.landing.fetchers import cursor as cursor_mod
from pipelines.landing.fetchers import filtered_pages
from pipelines.landing.fetchers.base import FetchContext, FetchError


def test_previous_run_is_the_latest_strictly_earlier_success():
    markers = {"2026-10-20": [{"mode": "backfill"}], "2026-10-21": [{"mode": "incremental"}], "2026-10-22": [{"mode": "incremental"}]}
    assert cursor_mod.previous_run_date(markers, "2026-10-22") == "2026-10-21"
    assert cursor_mod.previous_run_date(markers, "2026-10-20") == "2026-10-20"
    assert cursor_mod.previous_run_date({"2026-10-20": [{"mode": "incremental"}]}, "2026-10-20") is None


def test_window_floor_counts_calendar_days():
    assert cursor_mod.window_floor("2026-10-20", 10) == "2026-10-10"
    assert cursor_mod.window_floor("2026-10-20", 30) == "2026-09-20"


def _ctx(tmp_path, cursor):
    return FetchContext(
        source_name="sharadar", endpoint_name="stocks",
        source_config={"base_url": "https://api.example/v1.0", "auth": {}},
        endpoint={"path": "/data/stocks", "scope": "filtered_pages", "params": {"format": "csv", "limit": 4},
                  "window": {"param": "date.gte", "origin_column": "date", "settle_window_days": 10},
                  "page": {"sort_column": "ticker"}, "mode": "incremental"},
        request_defaults={"timeout_seconds": 5, "max_retries": 0},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date="2026-10-21", mode="incremental", write_target="local",
        landing_root=str(tmp_path / "root"), cursor=cursor, sleep=lambda seconds: None,
    )


def test_filtered_pages_refuses_to_call_the_api_without_a_date_bound(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("pipelines.landing.fetchers.base.download_to_file", lambda *a, **k: calls.append(a))
    with pytest.raises(FetchError, match="date bound"):
        filtered_pages.fetch(_ctx(tmp_path, cursor=None))
    assert calls == []


def test_filtered_pages_sends_the_window_param(tmp_path, monkeypatch):
    seen = []

    def fake_download(url, dest_path, timeout_seconds, headers=None, max_redirects=3):
        from urllib.parse import parse_qs, urlparse
        seen.append({k: v[0] for k, v in parse_qs(urlparse(url).query).items()})
        Path(dest_path).write_text('{"count": 0, "data": []}', encoding="utf-8")
        from pipelines.landing.http_client import DownloadResult
        return DownloadResult(status=200, size_bytes=24)

    monkeypatch.setattr("pipelines.landing.fetchers.base.download_to_file", fake_download)
    filtered_pages.fetch(_ctx(tmp_path, cursor="2026-10-10"))
    assert seen[0]["date.gte"] == "2026-10-10"
    assert "lastupdated.gte" not in seen[0]


import json
from pipelines.landing.fetchers import symbol_bars


def _alpaca_ctx(tmp_path, cursor, run_date):
    return FetchContext(
        source_name="alpaca",
        endpoint_name="daily_bars",
        source_config={"base_url": "https://data.alpaca.markets/v2", "auth": {}},
        endpoint={
            "path": "/stocks/bars",
            "scope": "symbol_bars",
            "params": {"timeframe": "1Day", "feed": "sip", "adjustment": "raw", "limit": 10000},
            "window": {"param": "start", "origin_column": "date", "settle_window_days": 10},
            "symbols": {"from_source": "sharadar", "from_endpoint": "tickers", "batch_size": 40},
            "mode": "incremental",
        },
        request_defaults={"timeout_seconds": 5, "max_retries": 0},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date=run_date,
        mode="incremental",
        write_target="local",
        landing_root=str(tmp_path / "root"),
        cursor=cursor,
        sleep=lambda seconds: None,
    )


def test_alpaca_incremental_starts_at_the_window_floor(monkeypatch, tmp_path):
    ctx = _alpaca_ctx(tmp_path, cursor="2026-10-10", run_date="2026-10-21")
    params = symbol_bars.request_window(ctx)
    assert params == {"start": "2026-10-10", "end": "2026-10-20"}


def test_alpaca_incremental_without_floor_fails(tmp_path):
    with pytest.raises(FetchError, match="date bound"):
        symbol_bars.request_window(_alpaca_ctx(tmp_path, cursor=None, run_date="2026-10-21"))


def test_fred_success_marker_written_only_when_every_series_landed(tmp_path):
    from pipelines.landing.run_batch import write_plain_success_marker
    path = write_plain_success_marker(
        write_target="local", landing_root=str(tmp_path), bucket="lakehouse", prefix="landing",
        source="fred", endpoint="series_observations", run_date="2026-10-21", mode="incremental",
        series_count=24, window_floor="2026-09-20",
    )
    assert path.endswith("landing/fred/series_observations/dt=2026-10-21/_SUCCESS.json")
    marker = json.loads(Path(path).read_text())
    assert (marker["mode"], marker["series_count"], marker["window_floor"]) == ("incremental", 24, "2026-09-20")


def test_fred_incremental_sends_full_history_realtime_start(monkeypatch, tmp_path):
    from pipelines.landing.http_client import ApiResponse
    import pipelines.landing.run_batch as run_batch_mod

    monkeypatch.setenv("FRED_API_KEY", "test_key")
    landing_root = tmp_path / "landing"
    marker_path = run_batch_mod.write_plain_success_marker(
        write_target="local",
        landing_root=str(landing_root),
        bucket="lakehouse",
        prefix="landing",
        source="fred",
        endpoint="series_observations",
        run_date="2026-10-20",
        mode="incremental",
        series_count=1,
        window_floor=None,
    )
    assert Path(marker_path).is_file()

    called_urls = []

    def fake_fetch(url, timeout_seconds, **kwargs):
        called_urls.append(url)
        if "/series/vintagedates" in url:
            return ApiResponse(status=200, payload={"vintage_dates": ["2026-09-25"], "count": 1})
        return ApiResponse(status=200, payload={"observations": [{"date": "2026-09-25", "value": "1.0"}], "count": 1})

    monkeypatch.setattr("pipelines.landing.ingest.fetch_json", fake_fetch)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_batch.py",
            "--config", "configs/sources/data_sources.yaml",
            "--source", "fred",
            "--endpoint", "series_observations",
            "--series-id", "DFF",
            "--run-date", "2026-10-21",
            "--mode", "incremental",
            "--write-target", "local",
            "--landing-root", str(landing_root),
            "--manifest-root", str(tmp_path / "manifests"),
        ],
    )
    run_batch_mod.main()

    obs_urls = [u for u in called_urls if "/series/observations" in u]
    assert len(obs_urls) >= 1
    assert any("realtime_start=1776-07-04" in u for u in obs_urls)
    assert not any("realtime_start=2026-09-20" in u for u in obs_urls)

    marker_file = landing_root / "landing" / "fred" / "series_observations" / "dt=2026-10-21" / "slot=manual" / "_SUCCESS.json"
    assert marker_file.is_file()
    marker = json.loads(marker_file.read_text(encoding="utf-8"))
    assert marker["mode"] == "incremental"
    assert marker["window_floor"] == "2026-09-20"


def test_fred_incremental_without_previous_run_keeps_full_history_realtime_start(monkeypatch, tmp_path):
    from pipelines.landing.http_client import ApiResponse
    import pipelines.landing.run_batch as run_batch_mod

    monkeypatch.setenv("FRED_API_KEY", "test_key")
    landing_root = tmp_path / "landing"

    called_urls = []

    def fake_fetch(url, timeout_seconds, **kwargs):
        called_urls.append(url)
        if "/series/vintagedates" in url:
            return ApiResponse(status=200, payload={"vintage_dates": ["2026-09-25"], "count": 1})
        return ApiResponse(status=200, payload={"observations": [{"date": "2026-09-25", "value": "1.0"}], "count": 1})

    monkeypatch.setattr("pipelines.landing.ingest.fetch_json", fake_fetch)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_batch.py",
            "--config", "configs/sources/data_sources.yaml",
            "--source", "fred",
            "--endpoint", "series_observations",
            "--series-id", "DFF",
            "--run-date", "2026-10-21",
            "--mode", "incremental",
            "--write-target", "local",
            "--landing-root", str(landing_root),
            "--manifest-root", str(tmp_path / "manifests"),
        ],
    )
    run_batch_mod.main()

    obs_urls = [u for u in called_urls if "/series/observations" in u]
    assert len(obs_urls) >= 1
    assert any("realtime_start=1776-07-04" in u for u in obs_urls)

    marker_file = landing_root / "landing" / "fred" / "series_observations" / "dt=2026-10-21" / "slot=manual" / "_SUCCESS.json"
    assert marker_file.is_file()
    marker = json.loads(marker_file.read_text(encoding="utf-8"))
    assert marker["mode"] == "incremental"
    assert marker["window_floor"] is None


def test_fred_incremental_sp500_sends_observation_start_without_realtime_start(monkeypatch, tmp_path):
    from pipelines.landing.http_client import ApiResponse
    import pipelines.landing.run_batch as run_batch_mod

    monkeypatch.setenv("FRED_API_KEY", "test_key")
    landing_root = tmp_path / "landing"
    marker_path = run_batch_mod.write_plain_success_marker(
        write_target="local",
        landing_root=str(landing_root),
        bucket="lakehouse",
        prefix="landing",
        source="fred",
        endpoint="series_observations",
        run_date="2026-10-20",
        mode="incremental",
        series_count=1,
        window_floor=None,
    )
    assert Path(marker_path).is_file()

    called_urls = []

    def fake_fetch(url, timeout_seconds, **kwargs):
        called_urls.append(url)
        return ApiResponse(status=200, payload={"observations": [{"date": "2026-09-25", "value": "5700"}], "count": 1})

    monkeypatch.setattr("pipelines.landing.ingest.fetch_json", fake_fetch)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_batch.py",
            "--config", "configs/sources/data_sources.yaml",
            "--source", "fred",
            "--endpoint", "series_observations",
            "--series-id", "SP500",
            "--run-date", "2026-10-21",
            "--mode", "incremental",
            "--write-target", "local",
            "--landing-root", str(landing_root),
            "--manifest-root", str(tmp_path / "manifests"),
        ],
    )
    run_batch_mod.main()

    obs_urls = [u for u in called_urls if "/series/observations" in u]
    assert len(obs_urls) == 1
    assert "observation_start=2010-01-01" in obs_urls[0]
    assert "realtime_start" not in obs_urls[0]
    assert "realtime_end" not in obs_urls[0]
    assert not any("/series/vintagedates" in u for u in called_urls)


