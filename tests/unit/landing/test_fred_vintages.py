from datetime import date, timedelta
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
import pytest

from pipelines.landing.fred_vintages import (
    ingest_series_with_vintage_windows,
    merge_payloads,
    plan_windows,
)
from pipelines.landing.http_client import ApiResponse


def test_plan_windows_empty():
    assert plan_windows([], 1500, "1776-07-04", "9999-12-31") == [("1776-07-04", "9999-12-31")]


def test_plan_windows_equal_to_max():
    vintages = ["2020-01-01", "2020-01-02", "2020-01-03"]
    assert plan_windows(vintages, 3, "1776-07-04", "9999-12-31") == [("1776-07-04", "9999-12-31")]


def test_plan_windows_max_plus_one():
    vintages = ["2020-01-01", "2020-01-02", "2020-01-03"]
    windows = plan_windows(vintages, 2, "1776-07-04", "9999-12-31")
    assert windows == [
        ("1776-07-04", "2020-01-02"),
        ("2020-01-03", "9999-12-31"),
    ]


def test_plan_windows_three_chunks_and_coverage():
    vintages = ["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04", "2020-01-05"]
    windows = plan_windows(vintages, 2, "1776-07-04", "9999-12-31")
    assert windows == [
        ("1776-07-04", "2020-01-02"),
        ("2020-01-03", "2020-01-04"),
        ("2020-01-05", "9999-12-31"),
    ]


def test_merge_payloads():
    p1 = {
        "realtime_start": "1776-07-04",
        "realtime_end": "2020-01-02",
        "observation_start": "2010-01-01",
        "count": 2,
        "observations": [
            {"date": "2020-01-01", "value": "1.0", "realtime_start": "1776-07-04"},
            {"date": "2020-01-02", "value": "1.1", "realtime_start": "2020-01-02"},
        ],
    }
    p2 = {
        "realtime_start": "2020-01-03",
        "realtime_end": "9999-12-31",
        "observation_start": "2010-01-01",
        "count": 1,
        "observations": [
            {"date": "2020-01-03", "value": "1.2", "realtime_start": "2020-01-03"},
        ],
    }
    windows = [("1776-07-04", "2020-01-02"), ("2020-01-03", "9999-12-31")]
    merged = merge_payloads([p1, p2], windows, vintage_count=3)

    assert merged["realtime_start"] == "1776-07-04"
    assert merged["realtime_end"] == "2020-01-02"
    assert merged["observation_start"] == "2010-01-01"
    assert merged["count"] == 3
    assert merged["vintage_count"] == 3
    assert merged["vintage_windows"] == [
        ["1776-07-04", "2020-01-02"],
        ["2020-01-03", "9999-12-31"],
    ]
    assert len(merged["observations"]) == 3
    assert merged["observations"][0]["date"] == "2020-01-01"
    assert merged["observations"][1]["date"] == "2020-01-02"
    assert merged["observations"][2]["date"] == "2020-01-03"


@pytest.fixture
def fake_config():
    return {
        "defaults": {
            "landing": {
                "bucket": "test-lakehouse",
                "prefix": "landing",
                "object_template": "{prefix}/{source}/{endpoint}/dt={run_date}/{partition_key}.json",
            },
            "request": {
                "timeout_seconds": 10,
                "max_retries": 0,
            },
        },
        "sources": {
            "fred": {
                "base_url": "https://api.stlouisfed.org/fred",
                "auth": {
                    "type": "query_param",
                    "param_name": "api_key",
                    "env_var": "FRED_API_KEY",
                },
                "rate_limit": {
                    "request_delay_seconds": 0.0,
                },
                "endpoints": {
                    "series_observations": {
                        "path": "/series/observations",
                        "params": {
                            "series_id": "{series_id}",
                            "file_type": "json",
                            "realtime_start": "1776-07-04",
                            "realtime_end": "9999-12-31",
                            "observation_start": "2010-01-01",
                        },
                        "vintage_windows": {
                            "vintage_dates_path": "/series/vintagedates",
                            "max_vintages_per_request": 2,
                            "no_vintage_series": ["SP500"],
                        },
                        "landing": {
                            "partition_key": "{series_id}",
                        },
                    },
                },
            },
        },
    }


def test_standard_series_windowing(tmp_path, fake_config, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "SECRET_KEY_123")
    calls = []

    def mock_fetch(url, timeout_seconds, request_defaults, before_attempt=None, **kwargs):
        calls.append(url)
        if "/series/vintagedates" in url:
            return ApiResponse(
                status=200,
                payload={
                    "count": 3,
                    "vintage_dates": ["2020-01-01", "2020-01-02", "2020-01-03"],
                },
                size_bytes=100,
            )
        if "realtime_start=1776-07-04" in url and "realtime_end=2020-01-02" in url:
            return ApiResponse(
                status=200,
                payload={
                    "count": 2,
                    "observations": [
                        {"date": "2020-01-01", "value": "1.0"},
                        {"date": "2020-01-02", "value": "1.1"},
                    ],
                },
                size_bytes=200,
            )
        if "realtime_start=2020-01-03" in url and "realtime_end=9999-12-31" in url:
            return ApiResponse(
                status=200,
                payload={
                    "count": 1,
                    "observations": [
                        {"date": "2020-01-03", "value": "1.2"},
                    ],
                },
                size_bytes=150,
            )
        return ApiResponse(status=500, payload={}, error="Unexpected call")

    monkeypatch.setattr("pipelines.landing.fred_vintages.fetch_with_retry", mock_fetch)

    written_path, resp = ingest_series_with_vintage_windows(
        config=fake_config,
        source_name="fred",
        endpoint_name="series_observations",
        values={"series_id": "DGS10"},
        run_date="2026-10-07",
        write_target="local",
        landing_root=str(tmp_path),
        quarantine_non_2xx=False,
    )

    assert len(calls) == 3
    assert "/series/vintagedates" in calls[0]
    assert "realtime_start=1776-07-04" in calls[1]
    assert "realtime_end=2020-01-02" in calls[1]
    assert "realtime_start=2020-01-03" in calls[2]
    assert "realtime_end=9999-12-31" in calls[2]

    out_file = Path(written_path)
    assert out_file.exists()
    assert out_file == tmp_path / "landing" / "fred" / "series_observations" / "dt=2026-10-07" / "DGS10.json"

    assert resp.status == 200
    assert resp.size_bytes == 350
    assert resp.payload["count"] == 3
    assert resp.payload["vintage_count"] == 3
    assert len(resp.payload["observations"]) == 3

    with out_file.open("r", encoding="utf-8") as f:
        envelope = json.load(f)
    assert envelope["response_status"] == 200
    assert envelope["payload"]["observations"] == [
        {"date": "2020-01-01", "value": "1.0"},
        {"date": "2020-01-02", "value": "1.1"},
        {"date": "2020-01-03", "value": "1.2"},
    ]
    assert envelope["request_params"]["vintage_windows"] == [
        ["1776-07-04", "2020-01-02"],
        ["2020-01-03", "9999-12-31"],
    ]

    content = out_file.read_text(encoding="utf-8")
    assert "SECRET_KEY_123" not in content


def test_no_vintage_series(tmp_path, fake_config, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "SECRET_KEY_123")
    calls = []

    def mock_fetch(url, timeout_seconds, request_defaults, before_attempt=None, **kwargs):
        calls.append(url)
        return ApiResponse(
            status=200,
            payload={
                "count": 1,
                "observations": [{"date": "2020-01-01", "value": "3000"}],
            },
            size_bytes=180,
        )

    monkeypatch.setattr("pipelines.landing.fred_vintages.fetch_with_retry", mock_fetch)

    written_path, resp = ingest_series_with_vintage_windows(
        config=fake_config,
        source_name="fred",
        endpoint_name="series_observations",
        values={"series_id": "SP500"},
        run_date="2026-10-07",
        write_target="local",
        landing_root=str(tmp_path),
        quarantine_non_2xx=False,
    )

    assert len(calls) == 1
    assert "/series/vintagedates" not in calls[0]
    assert "realtime_start" not in calls[0]
    assert "realtime_end" not in calls[0]
    assert "series_id=SP500" in calls[0]

    assert resp.status == 200
    assert resp.payload["vintage_windows"] == []
    assert resp.payload["vintage_count"] == 0

    content = Path(written_path).read_text(encoding="utf-8")
    assert "SECRET_KEY_123" not in content


def test_window_returns_400(tmp_path, fake_config, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "SECRET_KEY_123")
    calls = []

    def mock_fetch(url, timeout_seconds, request_defaults, before_attempt=None, **kwargs):
        calls.append(url)
        if "/series/vintagedates" in url:
            return ApiResponse(
                status=200,
                payload={
                    "count": 3,
                    "vintage_dates": ["2020-01-01", "2020-01-02", "2020-01-03"],
                },
                size_bytes=100,
            )
        return ApiResponse(
            status=400,
            payload={"error_code": 400, "error_message": "Bad request"},
            size_bytes=50,
        )

    monkeypatch.setattr("pipelines.landing.fred_vintages.fetch_with_retry", mock_fetch)

    written_path, resp = ingest_series_with_vintage_windows(
        config=fake_config,
        source_name="fred",
        endpoint_name="series_observations",
        values={"series_id": "DGS10"},
        run_date="2026-10-07",
        write_target="local",
        landing_root=str(tmp_path),
        quarantine_non_2xx=True,
    )

    assert resp.status == 400
    out_file = Path(written_path)
    assert out_file.exists()
    assert "dt=2026-10-07__non_2xx" in str(out_file)

    content = out_file.read_text(encoding="utf-8")
    assert "SECRET_KEY_123" not in content
    assert '"response_status": 400' in content


def test_vintagedates_count_greater_than_returned(tmp_path, fake_config, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "SECRET_KEY_123")

    def mock_fetch(url, timeout_seconds, request_defaults, before_attempt=None, **kwargs):
        return ApiResponse(
            status=200,
            payload={
                "count": 5,
                "vintage_dates": ["2020-01-01", "2020-01-02"],
            },
            size_bytes=100,
        )

    monkeypatch.setattr("pipelines.landing.fred_vintages.fetch_with_retry", mock_fetch)

    with pytest.raises(ValueError, match="reported count .* greater than returned items"):
        ingest_series_with_vintage_windows(
            config=fake_config,
            source_name="fred",
            endpoint_name="series_observations",
            values={"series_id": "DGS10"},
            run_date="2026-10-07",
            write_target="local",
            landing_root=str(tmp_path),
            quarantine_non_2xx=False,
        )


def test_ingest_with_3200_vintages_and_open_start_bound(tmp_path, fake_config, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "SECRET_KEY_123")

    start_d = date(2010, 1, 1)
    end_d = date(2026, 10, 14)
    total_days = (end_d - start_d).days
    dates_3200 = [
        (start_d + timedelta(days=round(i * total_days / 3199))).isoformat()
        for i in range(3200)
    ]
    assert dates_3200[0] == "2010-01-01"
    assert dates_3200[-1] == "2026-10-14"
    assert len(dates_3200) == 3200

    config_with_bound = dict(fake_config)
    params = dict(config_with_bound["sources"]["fred"]["endpoints"]["series_observations"]["params"])
    params["realtime_start"] = "2026-09-20"
    config_with_bound["sources"]["fred"]["endpoints"]["series_observations"]["params"] = params

    called_urls = []

    def mock_fetch(url, timeout_seconds, request_defaults, before_attempt=None, **kwargs):
        called_urls.append(url)
        if "/series/vintagedates" in url:
            return ApiResponse(
                status=200,
                payload={"count": 3200, "vintage_dates": dates_3200},
                size_bytes=5000,
            )
        return ApiResponse(
            status=200,
            payload={
                "count": 1,
                "observations": [{"date": "2026-09-20", "value": "1.0"}],
            },
            size_bytes=100,
        )

    monkeypatch.setattr("pipelines.landing.fred_vintages.fetch_with_retry", mock_fetch)

    written_path, resp = ingest_series_with_vintage_windows(
        config=config_with_bound,
        source_name="fred",
        endpoint_name="series_observations",
        values={"series_id": "DFF"},
        run_date="2026-10-21",
        write_target="local",
        landing_root=str(tmp_path),
        quarantine_non_2xx=False,
    )

    obs_urls = [u for u in called_urls if "/series/observations" in u]
    assert len(obs_urls) >= 1

    for u in obs_urls:
        qs = parse_qs(urlparse(u).query)
        assert "realtime_start" in qs, f"Missing realtime_start in {u}"
        assert "realtime_end" in qs, f"Missing realtime_end in {u}"
        rt_start = qs["realtime_start"][0]
        rt_end = qs["realtime_end"][0]
        assert rt_start >= "2026-09-20", f"realtime_start {rt_start} < 2026-09-20 in {u}"
        assert rt_start <= rt_end, f"realtime_start {rt_start} > realtime_end {rt_end} in {u}"

    assert resp.status == 200


def test_first_run_with_3200_vintages_preserves_windows_and_boundaries(tmp_path, fake_config, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "SECRET_KEY_123")

    start_d = date(2010, 1, 1)
    end_d = date(2026, 10, 14)
    total_days = (end_d - start_d).days
    dates_3200 = [
        (start_d + timedelta(days=round(i * total_days / 3199))).isoformat()
        for i in range(3200)
    ]

    windows = plan_windows(dates_3200, 1500, "1776-07-04", "9999-12-31")
    assert len(windows) == 3
    assert windows == [
        ("1776-07-04", dates_3200[1499]),
        (dates_3200[1500], dates_3200[2999]),
        (dates_3200[3000], "9999-12-31"),
    ]

    config_default = dict(fake_config)
    vintage_cfg = dict(config_default["sources"]["fred"]["endpoints"]["series_observations"]["vintage_windows"])
    vintage_cfg["max_vintages_per_request"] = 1500
    config_default["sources"]["fred"]["endpoints"]["series_observations"]["vintage_windows"] = vintage_cfg

    called_urls = []

    def mock_fetch(url, timeout_seconds, request_defaults, before_attempt=None, **kwargs):
        called_urls.append(url)
        if "/series/vintagedates" in url:
            return ApiResponse(
                status=200,
                payload={"count": 3200, "vintage_dates": dates_3200},
                size_bytes=5000,
            )
        return ApiResponse(
            status=200,
            payload={
                "count": 1,
                "observations": [{"date": "2020-01-01", "value": "1.0"}],
            },
            size_bytes=100,
        )

    monkeypatch.setattr("pipelines.landing.fred_vintages.fetch_with_retry", mock_fetch)

    written_path, resp = ingest_series_with_vintage_windows(
        config=config_default,
        source_name="fred",
        endpoint_name="series_observations",
        values={"series_id": "DFF"},
        run_date="2026-10-21",
        write_target="local",
        landing_root=str(tmp_path),
        quarantine_non_2xx=False,
    )

    obs_urls = [u for u in called_urls if "/series/observations" in u]
    assert len(obs_urls) == 3
    assert f"realtime_start=1776-07-04" in obs_urls[0]
    assert f"realtime_end={dates_3200[1499]}" in obs_urls[0]
    assert f"realtime_start={dates_3200[1500]}" in obs_urls[1]
    assert f"realtime_end={dates_3200[2999]}" in obs_urls[1]
    assert f"realtime_start={dates_3200[3000]}" in obs_urls[2]
    assert "realtime_end=9999-12-31" in obs_urls[2]

    assert resp.payload["vintage_windows"] == [list(w) for w in windows]


def test_sp500_with_bound_sends_observation_start_without_realtime_start(tmp_path, fake_config, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "SECRET_KEY_123")
    calls = []

    def mock_fetch(url, timeout_seconds, request_defaults, before_attempt=None, **kwargs):
        calls.append(url)
        return ApiResponse(
            status=200,
            payload={
                "count": 1,
                "observations": [{"date": "2026-09-20", "value": "5700"}],
            },
            size_bytes=180,
        )

    monkeypatch.setattr("pipelines.landing.fred_vintages.fetch_with_retry", mock_fetch)

    config_with_bound = dict(fake_config)
    params = dict(config_with_bound["sources"]["fred"]["endpoints"]["series_observations"]["params"])
    params["realtime_start"] = "2026-09-20"
    params["observation_start"] = "2010-01-01"
    config_with_bound["sources"]["fred"]["endpoints"]["series_observations"]["params"] = params

    written_path, resp = ingest_series_with_vintage_windows(
        config=config_with_bound,
        source_name="fred",
        endpoint_name="series_observations",
        values={"series_id": "SP500"},
        run_date="2026-10-21",
        write_target="local",
        landing_root=str(tmp_path),
        quarantine_non_2xx=False,
    )

    assert len(calls) == 1
    call_url = calls[0]
    assert "/series/vintagedates" not in call_url
    assert "series_id=SP500" in call_url
    assert "observation_start=2026-09-20" in call_url
    assert "realtime_start" not in call_url
    assert "realtime_end" not in call_url

    assert resp.status == 200
    assert resp.payload["vintage_windows"] == []
    assert resp.payload["vintage_count"] == 0

    with Path(written_path).open("r", encoding="utf-8") as f:
        envelope = json.load(f)
    assert envelope["request_params"]["observation_start"] == "2026-09-20"
    assert "realtime_start" not in envelope["request_params"]
    assert "realtime_end" not in envelope["request_params"]

