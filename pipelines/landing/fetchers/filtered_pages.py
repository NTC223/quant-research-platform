from __future__ import annotations

import csv
import json
import os
import tempfile
from pathlib import Path
from typing import Any

import yaml

from pipelines.landing.fetchers.base import (
    FetchContext,
    FetchError,
    LandedFile,
    build_request,
    download_with_retry,
    land_csv,
    require_ok,
)


def _contract_columns(source: str, endpoint: str) -> list[str] | None:
    try:
        root = Path(__file__).resolve().parents[3]
        contract_path = root / "contracts" / "raw" / source / f"raw_{source}_{endpoint}.schema.yaml"
        if not contract_path.is_file():
            candidates = list((root / "contracts" / "raw" / source).glob("*.schema.yaml"))
            for cand in candidates:
                try:
                    with open(cand, "r", encoding="utf-8") as f:
                        doc = yaml.safe_load(f)
                    if doc.get("source_endpoint") == endpoint:
                        contract_path = cand
                        break
                except Exception:
                    continue
        if contract_path.is_file():
            with open(contract_path, "r", encoding="utf-8") as f:
                doc = yaml.safe_load(f)
            return [(col.get("source") or col["name"]) for col in doc.get("columns", [])]
    except Exception:
        pass
    return None


def _resolve_header(ctx: FetchContext, rows: list[dict[str, Any]], sort_column: str) -> list[str]:
    contract_cols = _contract_columns(ctx.source_name, ctx.endpoint_name)
    if rows:
        first_row_keys = list(rows[0].keys())
        if contract_cols and set(first_row_keys) == set(contract_cols):
            return contract_cols
        return first_row_keys
    if contract_cols:
        return contract_cols
    return [sort_column]


def _format_cell(val: Any) -> str:
    if val is None:
        return ""
    return str(val)


def _write_csv_page(rows: list[dict[str, Any]], local_csv: str, header: list[str]) -> None:
    with open(local_csv, "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=header, quoting=csv.QUOTE_MINIMAL)
        writer.writeheader()
        for row in rows:
            writer.writerow({col: _format_cell(row.get(col)) for col in header})


def fetch(ctx: FetchContext) -> list[LandedFile]:
    label = f"{ctx.source_name}.{ctx.endpoint_name}"
    endpoint = ctx.endpoint
    window = endpoint.get("window") or {}
    filter_param = window.get("param")
    base_params = dict(endpoint.get("params", {}))
    cursor = ctx.cursor
    if cursor is None and ctx.mode == "backfill" and filter_param and filter_param in base_params:
        cursor = base_params[filter_param]
    if not filter_param or cursor is None:
        raise FetchError(f"{label}: filtered_pages needs an explicit date bound (window.param + floor); "
                         "without it the API silently returns only the last year (spec 2026-10-14 §2.1)")
    sort_column = (endpoint.get("page") or {}).get("sort_column")
    if not sort_column:
        raise FetchError(f"{label}: filtered_pages requires page.sort_column")
    limit = int(base_params["limit"])

    landed: list[LandedFile] = []
    keyset: str | None = None
    page_index = 0
    with tempfile.TemporaryDirectory(prefix="landing-pages-") as workdir:
        while True:
            params = {**base_params, "format": "json", filter_param: cursor, "sort": f"{sort_column}.asc"}
            if keyset is not None:
                params[f"{sort_column}.gte"] = keyset
            url, safe_url, safe_params, headers = build_request(ctx, params)
            part = f"page-{page_index:05d}"
            local_json = os.path.join(workdir, f"{part}.json")
            result = download_with_retry(ctx, url, local_json, headers)
            require_ok(ctx, result, safe_url)

            try:
                with open(local_json, "r", encoding="utf-8") as file:
                    payload = json.load(file)
            except Exception as exc:
                raise FetchError(f"{label}: failed to parse JSON from {safe_url}: {exc}") from exc
            finally:
                if os.path.exists(local_json):
                    os.remove(local_json)

            if isinstance(payload, dict):
                if "error" in payload:
                    raise FetchError(f"{label}: API returned error from {safe_url}: {payload['error']}")
                rows = payload.get("data")
                if rows is None:
                    rows = []
            elif isinstance(payload, list):
                rows = payload
            else:
                raise FetchError(f"{label}: unexpected JSON payload type: {type(payload).__name__}")

            header = _resolve_header(ctx, rows, sort_column)
            local_csv = os.path.join(workdir, f"{part}.csv")
            _write_csv_page(rows, local_csv, header)
            last_parsed_row = {k: _format_cell(v) for k, v in rows[-1].items()} if rows else {}
            page = land_csv(
                ctx, local_csv, part, safe_url, safe_params, result.status,
                cursor_used=cursor, group_column=sort_column,
                last_row=last_parsed_row,
            )
            os.remove(local_csv)
            landed.append(page)
            if page.row_count < limit:
                return landed
            next_keyset = page.last_row.get(sort_column)
            if not next_keyset or next_keyset == keyset:
                raise FetchError(
                    f"{label}: keyset paging cannot advance past {sort_column}={keyset!r} "
                    f"(a single key holds at least {limit} rows; raise params.limit)"
                )
            keyset = next_keyset
            page_index += 1
