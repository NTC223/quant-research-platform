from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
from typing import Any

from pipelines.landing.files import put_file, put_json
from pipelines.raw.contract import load_contract
from pipelines.raw.csv_landing import csv_source_columns
from tests.replay.scenario import ALL_RUNS, MAIN_LANDING_RUNS, RUNS, RunSpec


DEFAULT_SETTLE_WINDOW_DAYS = {
    ("sharadar", "stocks"): 10,
    ("sharadar", "daily"): 10,
    ("sharadar", "actions"): 10,
    ("sharadar", "fundamentals"): 30,
    ("sharadar", "funds"): 10,
    ("sharadar", "sp500"): 10,
    ("sharadar", "tickers"): None,
    ("alpaca", "daily_bars"): 10,
    ("fred", "series_observations"): 30,
}

CONTRACTS_ROOT = Path("contracts/raw")


def _calculate_content_info(content_str: str) -> tuple[str, int]:
    content_bytes = content_str.encode("utf-8")
    sha256 = hashlib.sha256(content_bytes).hexdigest()
    return sha256, len(content_bytes)


def _compute_window_floor(
    source: str,
    endpoint: str,
    run_date_str: str,
    mode: str,
    applied_dates: list[str],
) -> str | None:
    if mode == "backfill":
        return None
    if mode == "correction":
        return "2026-08-01"

    window_days = DEFAULT_SETTLE_WINDOW_DAYS.get((source, endpoint))
    if window_days is None:
        return None

    r_cur = date.fromisoformat(run_date_str)
    earlier = [date.fromisoformat(d) for d in applied_dates if date.fromisoformat(d) < r_cur]
    if not earlier:
        return None

    r_prev = max(earlier)
    return (r_prev - timedelta(days=window_days)).isoformat()


def build_all_landing(out_dir: Path | str, runs: list[RunSpec] | None = None) -> None:
    target_root = Path(out_dir).resolve()
    target_root.mkdir(parents=True, exist_ok=True)

    run_list = runs if runs is not None else MAIN_LANDING_RUNS

    seen_destinations: set[tuple[str, str, str, str]] = set()
    for run_spec in run_list:
        for (source, endpoint) in run_spec.deliveries:
            dest = (source, endpoint, run_spec.run_date, run_spec.mode)
            if dest in seen_destinations:
                raise ValueError(
                    f"Trùng đường dẫn landing trong cùng lần gọi build_all_landing: "
                    f"source={source}, endpoint={endpoint}, run_date={run_spec.run_date}, mode={run_spec.mode}"
                )
            seen_destinations.add(dest)

    delivered_dates_by_endpoint: dict[tuple[str, str], list[str]] = {}

    for run_spec in run_list:
        run_date = run_spec.run_date
        mode = run_spec.mode
        now_iso = datetime.now(timezone.utc).isoformat()

        for (source, endpoint), rows in run_spec.deliveries.items():
            applied_dates = delivered_dates_by_endpoint.setdefault((source, endpoint), [])
            window_floor = _compute_window_floor(source, endpoint, run_date, mode, applied_dates)
            if mode != "correction" and run_date not in applied_dates:
                applied_dates.append(run_date)

            if source == "fred" and endpoint == "series_observations":
                fred_endpoint_dir = f"{source}/{endpoint}/dt={run_date}"
                series_rows: dict[str, list[dict[str, Any]]] = {}
                for row in rows:
                    series_id = "DFF" if "5.25" in str(row.get("value")) else "DGS10"
                    series_rows.setdefault(series_id, []).append(row)

                for series_id, s_rows in series_rows.items():
                    envelope = {
                        "source": source,
                        "endpoint": endpoint,
                        "run_date": run_date,
                        "partition_key": series_id,
                        "requested_at": f"{run_date}T23:30:00Z",
                        "request_url": f"https://api.stlouisfed.org/fred/series/observations?series_id={series_id}",
                        "request_params": {"series_id": series_id},
                        "response_status": 200,
                        "payload": {
                            "observations": s_rows,
                        },
                    }
                    envelope_key = f"{fred_endpoint_dir}/{series_id}.json"
                    put_json("local", str(target_root), "lakehouse", envelope_key, envelope)

                marker = {
                    "source": source,
                    "endpoint": endpoint,
                    "run_date": run_date,
                    "mode": mode,
                    "series_count": len(series_rows),
                    "window_floor": window_floor,
                    "finished_at": now_iso,
                }
                success_key = f"{fred_endpoint_dir}/_SUCCESS.json"
                put_json("local", str(target_root), "lakehouse", success_key, marker)

            else:
                contract_path = CONTRACTS_ROOT / source / f"raw_{source}_{endpoint}.schema.yaml"
                contract = load_contract(contract_path)
                header = csv_source_columns(contract)

                with tempfile.NamedTemporaryFile("w+", encoding="utf-8", newline="", delete=False) as tf:
                    writer = csv.DictWriter(tf, fieldnames=header)
                    writer.writeheader()
                    for r in rows:
                        row_dict = {col: r.get(col, "") for col in header}
                        writer.writerow(row_dict)
                    tf.flush()
                    temp_csv_path = tf.name

                with open(temp_csv_path, "r", encoding="utf-8") as f:
                    content_str = f.read()
                content_sha256, content_bytes = _calculate_content_info(content_str)

                part = "page-00000"
                csv_key = f"{source}/{endpoint}/dt={run_date}/{mode}/{part}.csv"
                meta_key = f"{source}/{endpoint}/dt={run_date}/{mode}/{part}.meta.json"
                success_key = f"{source}/{endpoint}/dt={run_date}/{mode}/_SUCCESS.json"

                meta = {
                    "source": source,
                    "endpoint": endpoint,
                    "run_date": run_date,
                    "mode": mode,
                    "partition_key": f"{mode}/{part}",
                    "requested_at": f"{run_date}T23:30:00Z",
                    "request_url": f"https://api.example.com/{source}/{endpoint}",
                    "request_params": {},
                    "response_status": 200,
                    "content_sha256": content_sha256,
                    "content_bytes": content_bytes,
                    "row_count": len(rows),
                    "header": header,
                }

                marker = {
                    "source": source,
                    "endpoint": endpoint,
                    "run_date": run_date,
                    "mode": mode,
                    "file_count": 1,
                    "row_count": len(rows),
                    "window_floor": window_floor,
                    "finished_at": now_iso,
                }

                put_file("local", str(target_root), "lakehouse", csv_key, temp_csv_path, "text/csv")
                put_json("local", str(target_root), "lakehouse", meta_key, meta)
                put_json("local", str(target_root), "lakehouse", success_key, marker)
                Path(temp_csv_path).unlink(missing_ok=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sinh landing fixture R0–R5 theo layout thật.")
    parser.add_argument("--out", required=True, help="Thư mục ghi landing fixture.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    build_all_landing(args.out)


if __name__ == "__main__":
    main()
