import json
import zipfile
from pathlib import Path

import pytest

import pipelines.landing.fetchers.base as base
from pipelines.landing.fetchers import bulk_file
from pipelines.landing.fetchers.base import FetchContext, FetchError
from pipelines.landing.http_client import DownloadResult

CSV = "ticker,date,lastupdated\nZZA,2026-01-02,2026-01-05\nZZB,2026-01-02,2026-01-03\n"


def make_ctx(tmp_path) -> FetchContext:
    return FetchContext(
        source_name="sharadar",
        endpoint_name="stocks",
        source_config={
            "base_url": "https://api.example/v1.0",
            "auth": {"type": "header", "header_name": "x-api-key", "env_var": "TEST_SHARADAR_KEY"},
        },
        endpoint={"path": "/data/stocks", "scope": "bulk_file", "params": {"years": 10}, "mode": "backfill"},
        request_defaults={"timeout_seconds": 5, "max_retries": 2, "retry_backoff_factor": 2, "rate_limit_backoff_seconds": 60},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date="2026-10-05",
        mode="backfill",
        write_target="local",
        landing_root=str(tmp_path / "root"),
        sleep=lambda seconds: None,
    )


def fake_download(members: dict[str, str], calls: list, statuses: list[int] | None = None):
    pending = list(statuses or [])

    def _download(url, dest_path, timeout_seconds, headers=None, max_redirects=3):
        calls.append({"url": url, "headers": dict(headers or {})})
        if pending:
            return DownloadResult(status=pending.pop(0), size_bytes=0, error_body='{"error":"busy"}')
        with zipfile.ZipFile(dest_path, "w") as archive:
            for name, text in members.items():
                archive.writestr(name, text)
        return DownloadResult(status=200, size_bytes=Path(dest_path).stat().st_size)

    return _download


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("TEST_SHARADAR_KEY", "secret-key")


def test_lands_the_csv_then_its_meta(tmp_path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(base, "download_to_file", fake_download({"stocks.csv": CSV}, calls))
    ctx = make_ctx(tmp_path)

    landed = bulk_file.fetch(ctx)

    assert [item.key for item in landed] == ["landing/sharadar/stocks/dt=2026-10-05/backfill/stocks.csv"]
    assert landed[0].row_count == 2
    root = Path(ctx.landing_root)
    assert (root / landed[0].key).read_text(encoding="utf-8") == CSV
    meta = json.loads((root / "landing/sharadar/stocks/dt=2026-10-05/backfill/stocks.meta.json").read_text())
    assert meta["row_count"] == 2
    assert meta["mode"] == "backfill"
    assert meta["header"] == ["ticker", "date", "lastupdated"]
    assert meta["partition_key"] == "backfill/stocks"
    assert calls[0]["url"] == "https://api.example/v1.0/data/stocks?years=10"
    assert calls[0]["headers"] == {"x-api-key": "secret-key"}


def test_the_api_key_never_reaches_the_meta(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(base, "download_to_file", fake_download({"stocks.csv": CSV}, []))
    ctx = make_ctx(tmp_path)

    bulk_file.fetch(ctx)

    meta_text = (Path(ctx.landing_root) / "landing/sharadar/stocks/dt=2026-10-05/backfill/stocks.meta.json").read_text()
    assert "secret-key" not in meta_text


def test_query_param_auth_is_masked_in_the_meta(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(base, "download_to_file", fake_download({"x.csv": CSV}, []))
    ctx = make_ctx(tmp_path)
    ctx = FetchContext(**{
        **ctx.__dict__,
        "source_config": {
            "base_url": "https://api.example/v1.0",
            "auth": {"type": "query_param", "param_name": "api_key", "env_var": "TEST_SHARADAR_KEY"},
        },
    })

    bulk_file.fetch(ctx)

    meta_text = (Path(ctx.landing_root) / "landing/sharadar/stocks/dt=2026-10-05/backfill/x.meta.json").read_text()
    assert "secret-key" not in meta_text
    assert "api_key=%2A%2A%2A" in meta_text or "api_key=***" in meta_text


def test_non_200_is_a_fetch_error_and_lands_nothing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(base, "download_to_file", fake_download({}, [], statuses=[403]))
    ctx = make_ctx(tmp_path)

    with pytest.raises(FetchError, match="HTTP 403"):
        bulk_file.fetch(ctx)

    assert not (Path(ctx.landing_root) / "landing").exists()


def test_retries_a_5xx_then_succeeds(tmp_path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(base, "download_to_file", fake_download({"stocks.csv": CSV}, calls, statuses=[503]))

    landed = bulk_file.fetch(make_ctx(tmp_path))

    assert len(calls) == 2
    assert landed[0].row_count == 2


def test_a_body_that_is_not_a_zip_is_a_fetch_error(tmp_path, monkeypatch) -> None:
    def not_a_zip(url, dest_path, timeout_seconds, headers=None, max_redirects=3):
        Path(dest_path).write_text('{"error":"oops"}', encoding="utf-8")
        return DownloadResult(status=200, size_bytes=16)

    monkeypatch.setattr(base, "download_to_file", not_a_zip)

    with pytest.raises(FetchError, match="not a zip archive"):
        bulk_file.fetch(make_ctx(tmp_path))


def test_a_zip_without_csv_members_is_a_fetch_error(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(base, "download_to_file", fake_download({"readme.txt": "hello"}, []))

    with pytest.raises(FetchError, match="no .csv member"):
        bulk_file.fetch(make_ctx(tmp_path))


def test_multiple_members_each_get_their_own_part(tmp_path, monkeypatch) -> None:
    members = {"a.csv": CSV, "b.csv": "ticker,date,lastupdated\n"}
    monkeypatch.setattr(base, "download_to_file", fake_download(members, []))

    landed = bulk_file.fetch(make_ctx(tmp_path))

    assert [Path(item.key).name for item in landed] == ["a.csv", "b.csv"]
    assert [item.row_count for item in landed] == [2, 0]
