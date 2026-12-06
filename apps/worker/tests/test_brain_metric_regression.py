import csv
import datetime as dt
import glob
import json
import os
import polars as pl
import pytest

from app.services.metrics import yearly_metrics


def test_brain_yearly_metrics_match():
    dirs = sorted(glob.glob("docs/engine-parity/runs/round-*/brain/*"))
    valid_dirs = [
        d for d in dirs
        if os.path.exists(f"{d}/pnl_daily.csv") and os.path.exists(f"{d}/yearly.json")
    ]
    if not valid_dirs:
        pytest.skip("No brain runs found with pnl_daily.csv and yearly.json")

    empty_weights = pl.DataFrame(
        {"date": [], "security_id": [], "w": []},
        schema={"date": pl.Date, "security_id": pl.Utf8, "w": pl.Float64},
    )

    mismatches = []
    diff_1e4_runs = []
    total_checked = 0

    for d in valid_dirs:
        summary_path = f"{d}/summary.json"
        if os.path.exists(summary_path):
            with open(summary_path) as f:
                summary = json.load(f)
            if summary.get("bookSize", 20_000_000.0) != 20_000_000.0:
                continue

        with open(f"{d}/pnl_daily.csv") as f:
            rows = list(csv.DictReader(f))
        if len(rows) != 1236:
            continue

        pnl_df = pl.DataFrame({
            "date": [dt.date.fromisoformat(r["date"]) for r in rows],
            "pnl": [float(r["pnl"]) for r in rows],
        })

        ym = yearly_metrics(pnl_df, empty_weights, book_size=20_000_000.0)

        with open(f"{d}/yearly.json") as f:
            yearly_expected = json.load(f)

        for y_str, exp in yearly_expected.items():
            y = int(y_str)
            if y not in ym:
                mismatches.append((d, y, "missing year", exp))
                continue
            m = ym[y]
            total_checked += 1
            s_ok = round(m.sharpe, 2) == exp["sharpe"]
            r_ok = round(m.returns, 4) == exp["returns"]

            calc_dd = round(abs(m.max_drawdown), 4)
            exp_dd = exp["drawdown"]
            d_diff = abs(calc_dd - exp_dd)
            d_ok = d_diff <= 1e-4 + 1e-9
            if d_diff > 1e-9 and d_ok:
                diff_1e4_runs.append((d, y, calc_dd, exp_dd, abs(m.max_drawdown)))


            if not (s_ok and r_ok and d_ok):
                mismatches.append({
                    "run": d,
                    "year": y,
                    "calc_sharpe": round(m.sharpe, 2),
                    "exp_sharpe": exp["sharpe"],
                    "calc_returns": round(m.returns, 4),
                    "exp_returns": exp["returns"],
                    "calc_drawdown": calc_dd,
                    "exp_drawdown": exp_dd,
                    "d_diff": d_diff,
                })

    assert len(mismatches) == 0, (
        f"{len(mismatches)} / {total_checked} year-runs mismatched: {mismatches}"
    )
    assert len(diff_1e4_runs) == 2, (
        f"Kỳ vọng đúng 2 năm lệch 1e-4 (R12-01 2019 và R8-04 2023), thực tế {len(diff_1e4_runs)}: {diff_1e4_runs}"
    )
