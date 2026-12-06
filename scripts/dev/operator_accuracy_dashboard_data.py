#!/usr/bin/env python3
"""Gộp results.csv + operators.csv thành 1 file JSON nhỏ gọn cho trang heatmap
operator x nguồn (dashboard tĩnh, xem packages/operator_accuracy_dashboard/).

Không nhúng dữ liệu case/kịch bản -- chỉ roll-up sai số chuẩn hoá (NE) lớn nhất
mỗi cặp (operator, nguồn), cùng nhãn tệ nhất và số dòng gốc đã gộp.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

SOURCE_ORDER: list[str] = [
    "definition", "numpy", "scipy", "pandas", "bottleneck",
    "talib", "statsmodels", "qlib", "wq_brain",
]

CATEGORY_ORDER: list[str] = [
    "Arithmetic", "Logical", "Time Series", "Cross Sectional", "Group", "Transformational",
]

SEVERITY = {
    "MISMATCH": 7, "GATE_FAILED": 6, "KNOWN_DIVERGENCE": 5,
    "MATCH_WITH_SHIM": 4, "MATCH": 3, "INSUFFICIENT_DATA": 2,
    "NOT_APPLICABLE": 1, "NOT_INSTALLED": 0,
}
VALUED_LABELS = {"MATCH", "MATCH_WITH_SHIM", "MISMATCH", "KNOWN_DIVERGENCE"}


def load_categories(catalog_csv: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    with open(catalog_csv, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            mapping[row["operator"]] = row["category_wq"]
    return mapping


def load_environment(results_json: Path | None) -> dict:
    if results_json is None or not results_json.exists():
        return {}
    with open(results_json, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("environment", {})


def build(results_csv: Path, catalog_csv: Path, results_json: Path | None = None) -> dict:
    op_category = load_categories(catalog_csv)

    cells: dict[tuple[str, str], dict] = {}
    operators: set[str] = set()
    sources: set[str] = set()
    environment: dict = {}

    with open(results_csv, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            op = row["operator"]
            src = row["source"]
            label = row["label"]
            scenario = row["scenario"]
            operators.add(op)
            sources.add(src)

            key = (op, src)
            cell = cells.setdefault(key, {
                "max_ne": None, "min_mask": None, "worst_label": "NOT_APPLICABLE",
                "n_rows": 0, "note": "", "extreme_issue": False,
            })

            if scenario == "extreme":
                if label in ("MISMATCH", "KNOWN_DIVERGENCE"):
                    cell["extreme_issue"] = True
                continue

            cell["n_rows"] += 1

            if SEVERITY.get(label, -1) > SEVERITY.get(cell["worst_label"], -1):
                cell["worst_label"] = label
                if row.get("note"):
                    cell["note"] = row["note"]

            if label in VALUED_LABELS:
                ne_str = row["norm_max_err"]
                if ne_str and ne_str.lower() != "nan":
                    ne = float(ne_str)
                    if cell["max_ne"] is None or ne > cell["max_ne"]:
                        cell["max_ne"] = ne
                mask_str = row["mask_agreement"]
                if mask_str and mask_str.lower() != "nan":
                    mask = float(mask_str)
                    if cell["min_mask"] is None or mask < cell["min_mask"]:
                        cell["min_mask"] = mask

    srcs_sorted = [s for s in SOURCE_ORDER if s in sources]
    srcs_sorted += sorted(sources - set(SOURCE_ORDER))

    by_cat: dict[str, list[str]] = {}
    for op in operators:
        cat = op_category.get(op, "Khác")
        by_cat.setdefault(cat, []).append(op)
    for cat in by_cat:
        by_cat[cat].sort()

    ordered_cats = [c for c in CATEGORY_ORDER if c in by_cat]
    ordered_cats += sorted(c for c in by_cat if c not in CATEGORY_ORDER)

    categories = [{"name": c, "operators": by_cat[c]} for c in ordered_cats]

    cell_out: dict[str, dict] = {}
    label_counts: dict[str, int] = {}
    for (op, src), c in cells.items():
        cell_out[f"{op}|{src}"] = {
            "ne": c["max_ne"],
            "mask": c["min_mask"],
            "label": c["worst_label"],
            "n": c["n_rows"],
            "note": c["note"],
            "extreme_issue": c["extreme_issue"],
        }
        label_counts[c["worst_label"]] = label_counts.get(c["worst_label"], 0) + 1

    environment = load_environment(results_json)

    return {
        "sources": srcs_sorted,
        "source_versions": environment.get("sources", {}),
        "categories": categories,
        "cells": cell_out,
        "n_operators": len(operators),
        "n_sources": len(srcs_sorted),
        "label_counts": label_counts,
        "git_commit": environment.get("git_commit", ""),
        "operator_registry_version": environment.get("operator_registry_version", ""),
        "dsl_version": environment.get("dsl_version", ""),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=Path("docs/operator-audit/operators.csv"))
    parser.add_argument("--results-json", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    data = build(args.results, args.catalog, args.results_json)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"Đã xuất {data['n_operators']} operator x {data['n_sources']} nguồn -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
