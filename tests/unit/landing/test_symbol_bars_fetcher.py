import csv
import dataclasses
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

import pipelines.landing.fetchers.symbol_bars as symbol_bars
from pipelines.landing.fetchers.base import FetchContext
from pipelines.landing.files import build_file_key, read_json
from pipelines.landing.http_client import ApiResponse


def make_ctx(tmp_path: Path, mode: str = "incremental", symbols: list[str] | None = None, cursor: str | None = None) -> FetchContext:
    root = tmp_path / "root"
    root.mkdir(parents=True, exist_ok=True)
    symbols_spec = {"from_source": "sharadar", "from_endpoint": "tickers", "batch_size": 4}
    if symbols is not None:
        symbols_spec["symbol_list"] = symbols

    effective_cursor = cursor if cursor is not None else ("2026-10-02" if mode != "backfill" else None)
    return FetchContext(
        source_name="alpaca",
        endpoint_name="daily_bars",
        source_config={
            "base_url": "https://data.alpaca.markets/v2",
            "auth": {
                "type": "header",
                "headers": [
                    {"header_name": "APCA-API-KEY-ID", "env_var": "APCA_API_KEY_ID"},
                    {"header_name": "APCA-API-SECRET-KEY", "env_var": "APCA_API_SECRET_KEY"},
                ],
            },
            "rate_limit": {"request_delay_seconds": 0.4},
        },
        endpoint={
            "path": "/stocks/bars",
            "scope": "symbol_bars",
            "params": {"timeframe": "1Day", "feed": "sip", "adjustment": "raw", "limit": 10000},
            "window": {"param": "start", "origin_column": "date", "settle_window_days": 10},
            "symbols": symbols_spec,
            "mode": mode,
        },
        request_defaults={"timeout_seconds": 5, "max_retries": 1},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date="2026-10-12",
        mode=mode,
        write_target="local",
        landing_root=str(root),
        cursor=effective_cursor,
        sleep=lambda seconds: None,
    )


def test_extract_candidate_symbols_brkl1():
    row = {
        "table": "SEP",
        "ticker": "BRKL1",
        "relatedtickers": "BRKL",
    }
    candidates = symbol_bars.extract_candidate_symbols(row)
    assert "BRKL" in candidates
    assert "BRKL1" not in candidates


def test_extract_candidate_symbols_biggq_and_patterns():
    row = {
        "table": "SEP",
        "ticker": "BIGGQ",
        "relatedtickers": "BIG",
    }
    candidates = symbol_bars.extract_candidate_symbols(row)
    assert "BIGGQ" in candidates
    assert "BIGG" in candidates
    assert "BIG" in candidates


def test_symbol_bars_combines_multiple_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("APCA_API_KEY_ID", "key-id")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "secret-key")

    calls = []

    def fake_fetch_json(url, timeout_seconds, method="GET", body=None, headers=None):
        query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        calls.append(query)
        if query.get("page_token") is None:
            return ApiResponse(
                status=200,
                payload={
                    "bars": {
                        "AAPL": [
                            {
                                "t": "2024-01-02T05:00:00Z",
                                "o": 185.0,
                                "h": 187.0,
                                "l": 184.0,
                                "c": 186.0,
                                "v": 1000000.0,
                                "vw": 185.5,
                                "n": 50000,
                            }
                        ]
                    },
                    "next_page_token": "token_page_2",
                },
            )
        else:
            return ApiResponse(
                status=200,
                payload={
                    "bars": {
                        "AAPL": [
                            {
                                "t": "2024-01-03T05:00:00Z",
                                "o": 186.0,
                                "h": 188.0,
                                "l": 185.0,
                                "c": 187.5,
                                "v": 1200000.0,
                                "vw": 186.8,
                                "n": 55000,
                            }
                        ]
                    },
                    "next_page_token": None,
                },
            )

    monkeypatch.setattr(symbol_bars, "fetch_json", fake_fetch_json)

    ctx = make_ctx(tmp_path, symbols=["AAPL"])
    landed = symbol_bars.fetch(ctx)

    assert len(landed) == 1
    assert landed[0].row_count == 2
    assert len(calls) == 2
    assert calls[0].get("page_token") is None
    assert calls[1].get("page_token") == "token_page_2"
    assert calls[0]["end"] == "2026-10-11"

    csv_path = Path(ctx.landing_root) / landed[0].key
    with csv_path.open("r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))
    assert len(reader) == 2
    assert [r["date"] for r in reader] == ["2024-01-02", "2024-01-03"]


def test_symbol_bars_splits_batch_on_400_and_isolates_rejected_symbol(tmp_path, monkeypatch):
    monkeypatch.setenv("APCA_API_KEY_ID", "key-id")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "secret-key")

    symbols = ["A", "B", "BAD1", "C"]

    def fake_fetch_json(url, timeout_seconds, method="GET", body=None, headers=None):
        query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        req_symbols = query["symbols"].split(",")
        if "BAD1" in req_symbols:
            return ApiResponse(
                status=400,
                payload={"message": "invalid symbol: BAD1"},
                error="HTTP 400",
            )
        bars = {
            s: [
                {
                    "t": "2024-01-02T05:00:00Z",
                    "o": 10.0,
                    "h": 12.0,
                    "l": 9.0,
                    "c": 11.0,
                    "v": 500.0,
                    "vw": 10.5,
                    "n": 20,
                }
            ]
            for s in req_symbols
        }
        return ApiResponse(status=200, payload={"bars": bars, "next_page_token": None})

    monkeypatch.setattr(symbol_bars, "fetch_json", fake_fetch_json)

    ctx = dataclasses.replace(make_ctx(tmp_path, symbols=symbols), slot_id="alpaca_0030")
    landed = symbol_bars.fetch(ctx)

    total_rows = sum(item.row_count for item in landed)
    assert total_rows == 3

    rejected_key = build_file_key(
        ctx.landing_defaults["prefix"],
        ctx.source_name,
        ctx.endpoint_name,
        ctx.run_date,
        ctx.mode,
        "rejected_symbols.json",
        slot_id=ctx.slot_id,
    )
    rejected_data = read_json(
        ctx.write_target,
        ctx.landing_root,
        ctx.landing_defaults["bucket"],
        rejected_key,
    )
    assert rejected_data["rejected_symbols"] == ["BAD1"]


def test_symbol_bars_csv_matches_interface_header(tmp_path, monkeypatch):
    monkeypatch.setenv("APCA_API_KEY_ID", "key-id")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "secret-key")

    def fake_fetch_json(url, timeout_seconds, method="GET", body=None, headers=None):
        return ApiResponse(
            status=200,
            payload={
                "bars": {
                    "AAPL": [
                        {
                            "t": "2024-01-02T05:00:00Z",
                            "o": 185.0,
                            "h": 187.0,
                            "l": 184.0,
                            "c": 186.0,
                            "v": 1000000.0,
                            "vw": 185.5,
                            "n": 50000,
                        }
                    ]
                },
                "next_page_token": None,
            },
        )

    monkeypatch.setattr(symbol_bars, "fetch_json", fake_fetch_json)

    ctx = make_ctx(tmp_path, symbols=["AAPL"])
    landed = symbol_bars.fetch(ctx)

    assert len(landed) == 1
    csv_path = Path(ctx.landing_root) / landed[0].key
    with csv_path.open("r", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)

    expected_header = [
        "symbol",
        "date",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "vwap",
        "trade_count",
    ]
    assert header == expected_header


def test_reads_latest_finished_tickers_any_slot(tmp_path: Path) -> None:
    root = tmp_path / "lakehouse_landing"
    root.mkdir(parents=True, exist_ok=True)

    manual_dir = root / "landing" / "sharadar" / "tickers" / "dt=2026-10-30" / "slot=manual" / "backfill"
    manual_dir.mkdir(parents=True, exist_ok=True)
    (manual_dir / "_SUCCESS.json").write_text(
        '{"finished_at": "2026-10-30T10:00:00Z", "mode": "backfill", "slot_id": "manual"}',
        encoding="utf-8",
    )
    (manual_dir / "tickers.csv").write_text(
        "table,ticker,relatedtickers\nSEP,A,\nSF1,IGNORED,\n",
        encoding="utf-8",
    )

    ctx = FetchContext(
        source_name="alpaca",
        endpoint_name="daily_bars",
        source_config={},
        endpoint={"symbols": {"from_source": "sharadar", "from_endpoint": "tickers"}},
        request_defaults={},
        landing_defaults={"bucket": "lakehouse", "prefix": "landing"},
        run_date="2026-10-31",
        mode="incremental",
        write_target="local",
        landing_root=str(root),
    )

    assert symbol_bars.load_candidate_symbols(ctx) == ["A"]

    sharadar_dir = root / "landing" / "sharadar" / "tickers" / "dt=2026-10-30" / "slot=sharadar_1745" / "incremental"
    sharadar_dir.mkdir(parents=True, exist_ok=True)
    (sharadar_dir / "_SUCCESS.json").write_text(
        '{"finished_at": "2026-10-30T11:00:00Z", "mode": "incremental", "slot_id": "sharadar_1745"}',
        encoding="utf-8",
    )
    (sharadar_dir / "tickers.csv").write_text(
        "table,ticker,relatedtickers\nSEP,A,\nSEP,B,\nSF1,IGNORED,\n",
        encoding="utf-8",
    )

    assert symbol_bars.load_candidate_symbols(ctx) == ["A", "B"]

