from __future__ import annotations

import csv
import io
import os
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from pipelines.landing.fetchers.base import (
    FetchContext,
    FetchError,
    LandedFile,
    land_csv,
)
from pipelines.landing.files import SUCCESS_NAME, build_file_key, list_keys, put_json, read_json
from pipelines.landing.http_client import (
    ApiResponse,
    apply_header_auth,
    fetch_json,
    retry_decision,
)
from pipelines.landing.object_store import make_s3_client

HEADER = [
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

_VALID_SYMBOL_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


def extract_candidate_symbols(row: dict[str, str]) -> set[str]:
    raw_ticker = (row.get("ticker") or "").strip()
    related = (row.get("relatedtickers") or "").split()
    candidates: set[str] = set()

    if raw_ticker:
        candidates.add(raw_ticker)
        stripped = re.sub(r"\d+$", "", raw_ticker)
        if stripped:
            candidates.add(stripped)

    for item in related:
        cleaned = item.strip()
        if cleaned:
            candidates.add(cleaned)

    for cand in list(candidates):
        if len(cand) == 5 and cand.endswith("Q"):
            candidates.add(cand[:-1])

    return {c for c in candidates if _VALID_SYMBOL_RE.match(c)}


def _read_tickers_rows(ctx: FetchContext, key: str) -> list[dict[str, str]]:
    bucket = ctx.landing_defaults["bucket"]
    if ctx.write_target in {"local", "both"}:
        path = Path(ctx.landing_root) / key
        with open(path, "r", encoding="utf-8", newline="") as file:
            return list(csv.DictReader(file))
    s3 = make_s3_client()
    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8")
    return list(csv.DictReader(io.StringIO(body)))


def load_candidate_symbols(ctx: FetchContext) -> list[str]:
    endpoint = ctx.endpoint
    symbols_spec = endpoint.get("symbols", {})
    if "symbol_list" in symbols_spec:
        return sorted(set(symbols_spec["symbol_list"]))

    from_source = symbols_spec.get("from_source", "sharadar")
    from_endpoint = symbols_spec.get("from_endpoint", "tickers")
    prefix = ctx.landing_defaults["prefix"]
    bucket = ctx.landing_defaults["bucket"]
    search_prefix = f"{prefix}/{from_source}/{from_endpoint}/"

    run_date_obj = datetime.strptime(ctx.run_date, "%Y-%m-%d").date()
    all_keys = list_keys(ctx.write_target, ctx.landing_root, bucket, search_prefix)
    if ctx.mode == "backfill":
        session_d = ctx.run_date
        slot_marker = "/backfill/"
        matching_keys = [
            k for k in all_keys
            if f"dt={session_d}" in k and slot_marker in k and k.endswith(".csv")
        ]
        if not matching_keys:
            raise FetchError(
                f"{ctx.source_name}.{ctx.endpoint_name}: không tìm thấy file tickers CSV cho phiên {session_d} "
                f"({slot_marker}) trong {search_prefix}"
            )
    else:
        session_d = (run_date_obj - timedelta(days=1)).isoformat()
        session_marker = f"dt={session_d}/"
        all_keys_set = set(all_keys)

        dirs_with_csv: dict[str, list[str]] = {}
        for k in all_keys:
            if session_marker in k and k.endswith(".csv"):
                delivery_dir = k.rpartition("/")[0]
                dirs_with_csv.setdefault(delivery_dir, []).append(k)

        if not dirs_with_csv:
            raise FetchError(
                f"{ctx.source_name}.{ctx.endpoint_name}: không tìm thấy file tickers CSV cho phiên {session_d} "
                f"trong {search_prefix}"
            )

        def _delivery_key(delivery_dir: str) -> tuple:
            success_file = f"{delivery_dir}/{SUCCESS_NAME}"
            marker: dict[str, Any] = {}
            if success_file in all_keys_set:
                try:
                    marker = read_json(ctx.write_target, ctx.landing_root, bucket, success_file)
                except Exception:
                    marker = {}
            finished_at = marker.get("finished_at") or ""
            pulled_at = marker.get("pulled_at") or ""
            mode_val = marker.get("mode") or ""
            mode_rank = {"backfill": 1, "correction": 2, "incremental": 3}.get(mode_val, 0)
            slot_id_val = marker.get("slot_id") or ""
            return (finished_at, pulled_at, mode_rank, slot_id_val, delivery_dir)

        best_dir = max(dirs_with_csv.keys(), key=_delivery_key)
        matching_keys = dirs_with_csv[best_dir]

    symbols: set[str] = set()
    for key in matching_keys:
        rows = _read_tickers_rows(ctx, key)
        for row in rows:
            if (row.get("table") or "").strip() == "SEP":
                symbols.update(extract_candidate_symbols(row))

    if not symbols:
        raise FetchError(
            f"{ctx.source_name}.{ctx.endpoint_name}: không có mã SEP nào trong tickers của phiên {session_d} ({slot_marker})"
        )

    return sorted(symbols)


def _fetch_page(
    ctx: FetchContext,
    base_url: str,
    query_params: dict[str, Any],
    headers: dict[str, str],
    call_counter: list[int],
) -> ApiResponse:
    url = f"{base_url}?{urlencode(query_params)}"
    defaults = ctx.request_defaults
    max_retries = int(defaults.get("max_retries", 0))
    backoff_factor = float(defaults.get("retry_backoff_factor", 2))
    rate_limit_backoff = float(defaults.get("rate_limit_backoff_seconds", 60))
    timeout_seconds = int(defaults.get("timeout_seconds", 30))
    attempt = 0

    while True:
        ctx.wait()
        call_counter[0] += 1
        response = fetch_json(url=url, timeout_seconds=timeout_seconds, headers=headers)
        attempt += 1

        if response.status in (400, 422):
            return response

        decision = retry_decision(response, attempt, backoff_factor, rate_limit_backoff)
        if not decision.retry or attempt > max_retries:
            return response

        ctx.sleep(decision.wait_seconds)


def _fetch_batch_bars(
    ctx: FetchContext,
    base_url: str,
    batch: list[str],
    base_params: dict[str, Any],
    headers: dict[str, str],
    call_counter: list[int],
    rejected_symbols: list[str],
) -> list[dict[str, Any]]:
    page_token: str | None = None
    batch_bars: list[dict[str, Any]] = []

    while True:
        query = {**base_params, "symbols": ",".join(batch)}
        if page_token:
            query["page_token"] = page_token

        response = _fetch_page(ctx, base_url, query, headers, call_counter)

        if response.status in (400, 422):
            if len(batch) > 1:
                mid = len(batch) // 2
                left_batch = batch[:mid]
                right_batch = batch[mid:]
                left_bars = _fetch_batch_bars(
                    ctx, base_url, left_batch, base_params, headers, call_counter, rejected_symbols
                )
                right_bars = _fetch_batch_bars(
                    ctx, base_url, right_batch, base_params, headers, call_counter, rejected_symbols
                )
                return left_bars + right_bars
            rejected_symbols.append(batch[0])
            return []

        if response.status != 200:
            raise FetchError(
                f"{ctx.source_name}.{ctx.endpoint_name}: HTTP {response.status} - {response.error}"
            )

        payload = response.payload or {}
        bars_dict = payload.get("bars") or {}
        for sym, sym_bars in bars_dict.items():
            if not sym_bars:
                continue
            for bar in sym_bars:
                batch_bars.append({
                    "symbol": sym,
                    "date": str(bar.get("t", ""))[:10],
                    "open": bar.get("o"),
                    "high": bar.get("h"),
                    "low": bar.get("l"),
                    "close": bar.get("c"),
                    "volume": bar.get("v"),
                    "vwap": bar.get("vw"),
                    "trade_count": bar.get("n"),
                })

        next_token = payload.get("next_page_token")
        if not next_token:
            break
        if next_token == page_token:
            raise FetchError(f"{ctx.source_name}.{ctx.endpoint_name}: next_page_token lặp lại, dừng để không gọi vô hạn")
        page_token = next_token

    return batch_bars


def request_window(ctx: FetchContext) -> dict[str, str]:
    end_date = (datetime.strptime(ctx.run_date, "%Y-%m-%d").date() - timedelta(days=1)).isoformat()
    if ctx.mode == "backfill":
        return {"start": ctx.endpoint.get("params", {}).get("start", "2016-01-01"), "end": end_date}
    if ctx.cursor is None:
        raise FetchError(f"{ctx.source_name}.{ctx.endpoint_name}: incremental needs an explicit date bound (window floor)")
    return {"start": ctx.cursor, "end": end_date}


def fetch(ctx: FetchContext) -> list[LandedFile]:
    endpoint = ctx.endpoint
    symbols_spec = endpoint.get("symbols", {})
    batch_size = int(symbols_spec.get("batch_size", 40))

    params = dict(endpoint.get("params", {}))
    base_params = {**params, **request_window(ctx)}
    base_url = ctx.source_config["base_url"].rstrip("/") + endpoint["path"]
    headers = apply_header_auth(ctx.source_config.get("auth", {}))

    symbols = load_candidate_symbols(ctx)
    call_counter = [0]
    rejected_symbols: list[str] = []

    landed: list[LandedFile] = []
    part_index = 0
    safe_url = f"{ctx.source_config['base_url'].rstrip('/')}{endpoint['path']}"
    safe_params = dict(base_params)

    with tempfile.TemporaryDirectory(prefix="landing-symbol-bars-") as workdir:
        current_csv = os.path.join(workdir, f"part-{part_index:05d}.csv")
        file_handle = open(current_csv, "w", encoding="utf-8", newline="")
        writer = csv.DictWriter(file_handle, fieldnames=HEADER)
        writer.writeheader()
        current_file_rows = 0

        for i in range(0, len(symbols), batch_size):
            batch = symbols[i : i + batch_size]
            bars = _fetch_batch_bars(
                ctx, base_url, batch, base_params, headers, call_counter, rejected_symbols
            )
            for bar in bars:
                writer.writerow(bar)
                current_file_rows += 1
                if current_file_rows >= 200000:
                    file_handle.close()
                    part_name = f"part-{part_index:05d}"
                    landed_file = land_csv(
                        ctx, current_csv, part_name, safe_url, safe_params, 200
                    )
                    os.remove(current_csv)
                    landed.append(landed_file)

                    part_index += 1
                    current_csv = os.path.join(workdir, f"part-{part_index:05d}.csv")
                    file_handle = open(current_csv, "w", encoding="utf-8", newline="")
                    writer = csv.DictWriter(file_handle, fieldnames=HEADER)
                    writer.writeheader()
                    current_file_rows = 0

        file_handle.close()
        if current_file_rows > 0 or len(landed) == 0:
            part_name = f"part-{part_index:05d}"
            landed_file = land_csv(
                ctx, current_csv, part_name, safe_url, safe_params, 200
            )
            landed.append(landed_file)
        if os.path.exists(current_csv):
            os.remove(current_csv)

        prefix = ctx.landing_defaults["prefix"]
        bucket = ctx.landing_defaults["bucket"]
        rejected_key = build_file_key(
            prefix, ctx.source_name, ctx.endpoint_name, ctx.run_date, ctx.mode, "rejected_symbols.json", slot_id=ctx.slot_id
        )
        put_json(
            ctx.write_target,
            ctx.landing_root,
            bucket,
            rejected_key,
            {
                "rejected_symbols": rejected_symbols,
                "count": len(rejected_symbols),
                "call_count": call_counter[0],
            },
        )

    return landed
