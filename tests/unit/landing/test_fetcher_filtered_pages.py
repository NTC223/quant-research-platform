import csv
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

import pipelines.landing.fetchers.base as base
from pipelines.landing.fetchers import filtered_pages
from pipelines.landing.fetchers.base import FetchContext, FetchError
from pipelines.landing.http_client import DownloadResult

HEADER = ["ticker", "date", "lastupdated"]


def rows_for(counts: dict[str, int]) -> list[dict[str, str]]:
    return [
        {"ticker": ticker, "date": f"2026-01-{day:02d}", "lastupdated": "2026-02-01"}
        for ticker, n in sorted(counts.items())
        for day in range(1, n + 1)
    ]


def fake_api(dataset: list[dict[str, Any]], calls: list, ignore_sort: bool = False):
    def _download(url, dest_path, timeout_seconds, headers=None, max_redirects=3):
        query = {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}
        calls.append(query)
        selected = [row for row in dataset if row["date"] >= query["date.gte"]]
        if "ticker.gte" in query:
            selected = [row for row in selected if row["ticker"] >= query["ticker.gte"]]
        if query.get("sort") == "ticker.asc" and not ignore_sort:
            selected.sort(key=lambda row: row["ticker"])
        else:
            selected.sort(key=lambda row: (row["date"], row["ticker"]), reverse=True)
        page = selected[: int(query["limit"])]
        with open(dest_path, "w", encoding="utf-8") as file:
            json.dump({"count": len(page), "data": page}, file)
        return DownloadResult(status=200, size_bytes=Path(dest_path).stat().st_size)

    return _download


def make_ctx(tmp_path, limit=4, cursor="2026-01-01", page=None, mode="incremental", params=None) -> FetchContext:
    endpoint_params = {"format": "csv", "limit": limit}
    if params:
        endpoint_params.update(params)
    return FetchContext(
        source_name="sharadar",
        endpoint_name="stocks",
        source_config={"base_url": "https://api.example/v1.0", "auth": {}},
        endpoint={
            "path": "/data/stocks",
            "scope": "filtered_pages",
            "params": endpoint_params,
            "window": {"param": "date.gte", "origin_column": "date", "settle_window_days": 10},
            "page": {"sort_column": "ticker"} if page is None else page,
            "mode": mode,
        },
        request_defaults={"timeout_seconds": 5, "max_retries": 1},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date="2026-10-05",
        mode=mode,
        write_target="local",
        landing_root=str(tmp_path / "root"),
        cursor=cursor,
        sleep=lambda seconds: None,
    )


def landed_rows(ctx, landed) -> set[tuple[str, str]]:
    seen: set[tuple[str, str]] = set()
    for item in landed:
        with open(Path(ctx.landing_root) / item.key, encoding="utf-8", newline="") as file:
            seen.update((row["ticker"], row["date"]) for row in csv.DictReader(file))
    return seen


def test_a_single_short_page_is_one_request(tmp_path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(base, "download_to_file", fake_api(rows_for({"ZZA": 3}), calls))
    ctx = make_ctx(tmp_path)

    landed = filtered_pages.fetch(ctx)

    assert [item.row_count for item in landed] == [3]
    assert [Path(item.key).name for item in landed] == ["page-00000.csv"]
    assert calls == [{"format": "json", "limit": "4", "date.gte": "2026-01-01", "sort": "ticker.asc"}]


def test_full_pages_advance_by_the_last_key_and_lose_no_row(tmp_path, monkeypatch) -> None:
    calls: list = []
    dataset = rows_for({"ZZA": 3, "ZZB": 3, "ZZC": 1})
    monkeypatch.setattr(base, "download_to_file", fake_api(dataset, calls))
    ctx = make_ctx(tmp_path)

    landed = filtered_pages.fetch(ctx)

    assert landed_rows(ctx, landed) == {(row["ticker"], row["date"]) for row in dataset}
    assert [call.get("ticker.gte") for call in calls] == [None, "ZZB", "ZZC"]
    assert [item.row_count for item in landed] == [4, 4, 1]
    assert all("offset" not in call and "skip" not in call for call in calls)


def test_a_last_page_exactly_at_the_limit_costs_one_extra_short_page(tmp_path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(base, "download_to_file", fake_api(rows_for({"ZZA": 2, "ZZB": 2}), calls))
    ctx = make_ctx(tmp_path)

    landed = filtered_pages.fetch(ctx)

    assert [item.row_count for item in landed] == [4, 2]
    assert len(calls) == 2


def test_no_rows_at_all_lands_one_header_only_page(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(base, "download_to_file", fake_api([], []))

    landed = filtered_pages.fetch(make_ctx(tmp_path))

    assert [item.row_count for item in landed] == [0]


def test_a_server_that_ignores_the_sort_is_caught_before_anything_is_landed(tmp_path, monkeypatch) -> None:
    dataset = rows_for({"ZZA": 2, "ZZB": 2})
    monkeypatch.setattr(base, "download_to_file", fake_api(dataset, [], ignore_sort=True))
    ctx = make_ctx(tmp_path)

    with pytest.raises(FetchError, match="not grouped by 'ticker'"):
        filtered_pages.fetch(ctx)

    assert not (Path(ctx.landing_root) / "landing").exists()


def test_one_key_that_fills_a_whole_page_fails_instead_of_looping_forever(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(base, "download_to_file", fake_api(rows_for({"ZZA": 9}), []))

    with pytest.raises(FetchError, match="cannot advance"):
        filtered_pages.fetch(make_ctx(tmp_path))


def test_the_cursor_is_recorded_in_every_meta(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(base, "download_to_file", fake_api(rows_for({"ZZA": 1}), []))
    ctx = make_ctx(tmp_path, cursor="2026-01-15")

    landed = filtered_pages.fetch(ctx)

    meta_path = Path(ctx.landing_root) / landed[0].key.replace(".csv", ".meta.json")
    assert json.loads(meta_path.read_text())["request_params"]["date.gte"] == "2026-01-15"


def test_a_missing_cursor_is_refused_before_any_request(tmp_path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(base, "download_to_file", fake_api([], calls))

    with pytest.raises(FetchError, match="date bound"):
        filtered_pages.fetch(make_ctx(tmp_path, cursor=None))

    assert calls == []


def test_backfill_uses_a_floor_declared_in_params(tmp_path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(base, "download_to_file", fake_api(rows_for({"SPY": 1}), calls))
    ctx = make_ctx(tmp_path, cursor=None, mode="backfill", params={"date.gte": "2016-01-01"})

    landed = filtered_pages.fetch(ctx)

    assert len(calls) == 1
    assert calls[0]["date.gte"] == "2016-01-01"


def test_backfill_without_a_declared_floor_is_still_refused(tmp_path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(base, "download_to_file", fake_api([], calls))
    ctx = make_ctx(tmp_path, cursor=None, mode="backfill")

    with pytest.raises(FetchError, match="date bound"):
        filtered_pages.fetch(ctx)

    assert calls == []


def test_a_missing_sort_column_is_refused_before_any_request(tmp_path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(base, "download_to_file", fake_api([], calls))

    with pytest.raises(FetchError, match="page.sort_column"):
        filtered_pages.fetch(make_ctx(tmp_path, page={}))

    assert calls == []


def test_an_http_error_mid_way_raises(tmp_path, monkeypatch) -> None:
    real = fake_api(rows_for({"ZZA": 3, "ZZB": 3}), [])
    count = {"n": 0}

    def flaky(url, dest_path, timeout_seconds, headers=None, max_redirects=3):
        count["n"] += 1
        if count["n"] == 2:
            return DownloadResult(status=403, size_bytes=0, error_body='{"error":"Exceeds free tier"}')
        return real(url, dest_path, timeout_seconds, headers, max_redirects)

    monkeypatch.setattr(base, "download_to_file", flaky)

    with pytest.raises(FetchError, match="HTTP 403"):
        filtered_pages.fetch(make_ctx(tmp_path))


def test_json_page_with_commas_and_quotes_lands_valid_csv(tmp_path, monkeypatch) -> None:
    calls: list = []
    dataset = [
        {
            "ticker": "ENLAY",
            "date": "2026-09-30",
            "name": "ENEL FINANCE AMERICA, LLC",
            "units": 0,
            "value": 0.6,
            "note": None,
        },
        {
            "ticker": "FOOB",
            "date": "2026-09-30",
            "name": 'Say "Hello, World!"',
            "units": 100,
            "value": 0.0,
            "note": "A note with, comma",
        },
    ]
    monkeypatch.setattr(base, "download_to_file", fake_api(dataset, calls))
    ctx = make_ctx(tmp_path, limit=10)

    landed = filtered_pages.fetch(ctx)

    assert len(landed) == 1
    csv_file = Path(ctx.landing_root) / landed[0].key
    with open(csv_file, "r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        rows = list(reader)

    assert header == ["ticker", "date", "name", "units", "value", "note"]
    assert len(rows) == 2
    assert len(rows[0]) == len(header)
    assert rows[0][0] == "ENLAY"
    assert rows[0][1] == "2026-09-30"
    assert rows[0][2] == "ENEL FINANCE AMERICA, LLC"
    assert rows[0][3] == "0"
    assert rows[0][4] == "0.6"
    assert rows[0][5] == ""
    assert len(rows[1]) == len(header)
    assert rows[1][0] == "FOOB"
    assert rows[1][2] == 'Say "Hello, World!"'
    assert rows[1][3] == "100"
    assert rows[1][4] == "0.0"
    assert rows[1][5] == "A note with, comma"


def test_keyset_paging_with_commas_and_quotes_advances_correctly(tmp_path, monkeypatch) -> None:
    calls: list = []
    dataset = [
        {"ticker": "AAA", "date": "2026-01-01", "name": "Company A, Inc."},
        {"ticker": "BBB", "date": "2026-01-01", "name": 'Company "B" Corp'},
        {"ticker": "CCC", "date": "2026-01-01", "name": "Company C, LLC"},
    ]
    monkeypatch.setattr(base, "download_to_file", fake_api(dataset, calls))
    ctx = make_ctx(tmp_path, limit=2)

    landed = filtered_pages.fetch(ctx)

    assert len(landed) == 3
    read_rows = []
    for item in landed:
        with open(Path(ctx.landing_root) / item.key, encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            h = next(reader)
            for r in reader:
                read_rows.append(dict(zip(h, r)))
    assert {r["name"] for r in read_rows} == {"Company A, Inc.", 'Company "B" Corp', "Company C, LLC"}

