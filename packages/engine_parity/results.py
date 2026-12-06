from __future__ import annotations

import csv
from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any


@dataclass
class AlphaResult:
    alpha_id: str
    side: str
    daily: list[tuple[str, float]]
    yearly: dict[int, dict[str, Any]]
    summary: dict[str, Any]
    provenance: dict[str, Any]
    turnover_daily: list[tuple[str, float]] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)


def write_result(root: Path | str, result: AlphaResult) -> Path:
    out_dir = Path(root) / result.side / result.alpha_id
    out_dir.mkdir(parents=True, exist_ok=True)

    csv_path = out_dir / "pnl_daily.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["date", "pnl", "cum_pnl"])
        cum = 0.0
        for d, pnl in result.daily:
            cum += float(pnl)
            writer.writerow([d, repr(float(pnl)), repr(cum)])

    yearly_path = out_dir / "yearly.json"
    with open(yearly_path, "w", encoding="utf-8") as f:
        json.dump({str(k): v for k, v in result.yearly.items()}, f, indent=2)

    summary_path = out_dir / "summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(result.summary, f, indent=2)

    prov_path = out_dir / "provenance.json"
    with open(prov_path, "w", encoding="utf-8") as f:
        json.dump(result.provenance, f, indent=2)

    if result.turnover_daily:
        turnover_csv_path = out_dir / "turnover_daily.csv"
        with open(turnover_csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(["date", "turnover"])
            for d, to in result.turnover_daily:
                writer.writerow([d, repr(float(to))])

    if result.checks:
        checks_path = out_dir / "checks.json"
        with open(checks_path, "w", encoding="utf-8") as f:
            json.dump(result.checks, f, indent=2)

    return out_dir


def read_result(root: Path | str, side: str, alpha_id: str) -> AlphaResult:
    target_dir = Path(root) / side / alpha_id

    daily: list[tuple[str, float]] = []
    csv_path = target_dir / "pnl_daily.csv"
    if csv_path.exists():
        with open(csv_path, "r", newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if header:
                for row in reader:
                    if row:
                        daily.append((row[0], float(row[1])))

    yearly: dict[int, dict[str, Any]] = {}
    yearly_path = target_dir / "yearly.json"
    if yearly_path.exists():
        with open(yearly_path, "r", encoding="utf-8") as f:
            raw_yearly = json.load(f)
            yearly = {int(k): v for k, v in raw_yearly.items()}

    summary: dict[str, Any] = {}
    summary_path = target_dir / "summary.json"
    if summary_path.exists():
        with open(summary_path, "r", encoding="utf-8") as f:
            summary = json.load(f)

    provenance: dict[str, Any] = {}
    prov_path = target_dir / "provenance.json"
    if prov_path.exists():
        with open(prov_path, "r", encoding="utf-8") as f:
            provenance = json.load(f)

    turnover_daily: list[tuple[str, float]] = []
    turnover_csv_path = target_dir / "turnover_daily.csv"
    if turnover_csv_path.exists():
        with open(turnover_csv_path, "r", newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if header:
                for row in reader:
                    if row:
                        turnover_daily.append((row[0], float(row[1])))

    checks: list[dict[str, Any]] = []
    checks_path = target_dir / "checks.json"
    if checks_path.exists():
        with open(checks_path, "r", encoding="utf-8") as f:
            checks = json.load(f)

    return AlphaResult(
        alpha_id=alpha_id,
        side=side,
        daily=daily,
        yearly=yearly,
        summary=summary,
        provenance=provenance,
        turnover_daily=turnover_daily,
        checks=checks,
    )
