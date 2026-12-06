#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
_PACKAGES_DIR = REPO_ROOT / "packages"
_WORKER_DIR = REPO_ROOT / "apps" / "worker"

_SCRIPT_DIR = Path(__file__).resolve().parent

sys.path = [p for p in sys.path if (Path(p).resolve() if p else Path.cwd().resolve()) != _SCRIPT_DIR]
sys.path = [
    p for p in sys.path
    if (Path(p).resolve() if p else Path.cwd().resolve()) not in (_PACKAGES_DIR.resolve(), _WORKER_DIR.resolve())
]
sys.path.insert(0, str(_WORKER_DIR))
sys.path.insert(0, str(_PACKAGES_DIR))


def cmd_run(args: argparse.Namespace) -> int:
    from pyiceberg.catalog import load_catalog
    from engine_parity.alphas import alphas_of_round, load_alphas
    from engine_parity.results import write_result
    from engine_parity.runner import run_alpha

    alphas_path = Path(args.alphas) if args.alphas else REPO_ROOT / "docs" / "engine-parity" / "alphas.yaml"
    all_alphas = load_alphas(alphas_path)
    round_alphas = alphas_of_round(all_alphas, args.round)

    if args.only:
        known_ids = {a.id for a in round_alphas}
        unknown = [item for item in args.only if item not in known_ids]
        if unknown:
            print(f"Error: Unknown alpha id(s) for round {args.round}: {', '.join(unknown)}", file=sys.stderr)
            return 2
        only_set = set(args.only)
        alphas_to_run = [a for a in round_alphas if a.id in only_set]
    else:
        alphas_to_run = round_alphas

    anchor_date = dt.date.fromisoformat(args.anchor_date) if args.anchor_date else None
    out_root = Path(args.out or (REPO_ROOT / "docs" / "engine-parity" / "runs")) / f"round-{args.round}" / args.label

    catalog = load_catalog("default")
    had_error = False

    for spec in alphas_to_run:
        try:
            result, weights = run_alpha(spec, catalog=catalog, anchor_date=anchor_date)
            out_dir = write_result(out_root, result)
            weights.write_parquet(out_dir / "weights.parquet")
            s = result.summary
            print(f"{spec.id} {s['sharpe']} {s['turnover']} {s['long_count']} {s['short_count']}")
        except Exception as e:
            had_error = True
            print(f"{spec.id}: {e}", file=sys.stderr)

    return 1 if had_error else 0


def cmd_ingest(args: argparse.Namespace) -> int:
    import json
    import yaml
    from engine_parity.alphas import alphas_of_round, load_alphas
    from engine_parity.brain_har import HarMismatch, match_alphas, parse_har, to_result
    from engine_parity.results import AlphaResult, write_result

    alphas_path = Path(args.alphas) if args.alphas else REPO_ROOT / "docs" / "engine-parity" / "alphas.yaml"
    all_alphas = load_alphas(alphas_path)
    round_alphas = alphas_of_round(all_alphas, args.round)
    specs_by_id = {a.id: a for a in round_alphas}

    out_root = Path(args.out or (REPO_ROOT / "docs" / "engine-parity" / "runs")) / f"round-{args.round}"

    if args.manual:
        manual_path = Path(args.manual)
        with open(manual_path, "r", encoding="utf-8") as f:
            manual_data = yaml.safe_load(f) or {}

        matched_results: list[AlphaResult] = []
        for alpha_id, content in manual_data.items():
            if alpha_id not in specs_by_id:
                print(f"Error: Alpha {alpha_id} in manual file not found in round {args.round}", file=sys.stderr)
                return 2
            raw_yearly = content.get("yearly") or {}
            yearly = {int(k): v for k, v in raw_yearly.items()}
            summary = content.get("summary") or {}
            res = AlphaResult(
                alpha_id=alpha_id,
                side="brain",
                daily=[],
                yearly=yearly,
                summary=summary,
                provenance={"has_daily": False, "window": ["2019-01-01", "2023-12-31"], "source": "manual"},
            )
            matched_results.append(res)

        for res in matched_results:
            write_result(out_root, res)

        matched_ids = {r.alpha_id for r in matched_results}
        missing = [a.id for a in round_alphas if a.id not in matched_ids]
        if missing:
            print(f"Alpha chưa có trong manual: {', '.join(missing)}")
        return 0

    if not args.har:
        print("Error: Either --har or --manual must be specified", file=sys.stderr)
        return 2

    combined_entries: list[dict] = []
    for har_path_str in args.har:
        har_path = Path(har_path_str)
        if not har_path.exists():
            print(f"Error: HAR file not found: {har_path}", file=sys.stderr)
            return 2
        with open(har_path, "r", encoding="utf-8") as f:
            har_json = json.load(f)
        entries = har_json.get("log", {}).get("entries", [])
        combined_entries.extend(entries)

    combined_har = {"log": {"entries": combined_entries}}
    parsed = parse_har(combined_har)

    try:
        matched = match_alphas(parsed, round_alphas)
    except HarMismatch as e:
        print(f"HarMismatch: {e}", file=sys.stderr)
        return 2

    results_to_write = []
    for alpha_id, entry in matched.items():
        spec = specs_by_id[alpha_id]
        res = to_result(spec, entry)
        results_to_write.append(res)

    for res in results_to_write:
        write_result(out_root, res)

    matched_ids = set(matched.keys())
    missing = [a.id for a in round_alphas if a.id not in matched_ids]
    if missing:
        print(f"Alpha chưa có trong HAR: {', '.join(missing)}")

    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    from engine_parity.alphas import alphas_of_round, load_alphas
    from engine_parity.compare import WindowMismatch, compare_alpha, render_report
    from engine_parity.results import read_result

    alphas_path = Path(args.alphas) if args.alphas else REPO_ROOT / "docs" / "engine-parity" / "alphas.yaml"
    all_alphas = load_alphas(alphas_path)
    round_alphas = alphas_of_round(all_alphas, args.round)

    round_root = Path(args.out or (REPO_ROOT / "docs" / "engine-parity" / "runs")) / f"round-{args.round}"
    ours_root = round_root / args.label
    brain_root = round_root

    compared_rows = []
    missing_brain = []

    for spec in round_alphas:
        ours_dir = ours_root / "ours" / spec.id
        brain_dir = brain_root / "brain" / spec.id

        if not ours_dir.exists():
            continue

        if not brain_dir.exists():
            missing_brain.append(spec)
            continue

        ours_res = read_result(ours_root, "ours", spec.id)
        brain_res = read_result(brain_root, "brain", spec.id)

        try:
            row = compare_alpha(ours_res, brain_res)
            compared_rows.append(row)
        except WindowMismatch as e:
            print(f"WindowMismatch: {e}", file=sys.stderr)
            return 2

    report_text = render_report(
        round_no=args.round,
        label=args.label,
        rows=compared_rows,
        specs=round_alphas,
        missing_brain=missing_brain,
    )

    report_file = ours_root / "report.md"
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(report_text, encoding="utf-8")

    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Engine vs WorldQuant BRAIN parity tool")
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    run_parser = subparsers.add_parser("run", help="Chạy lượt alpha phía ta bằng đúng code của worker")
    run_parser.add_argument("--round", type=int, required=True, help="Số thứ tự round (ví dụ 1)")
    run_parser.add_argument("--only", nargs="+", default=None, help="Chỉ chạy các alpha id được chỉ định")
    run_parser.add_argument("--label", default="current", help="Nhãn trạng thái code (mặc định: current)")
    run_parser.add_argument("--anchor-date", default=None, help="Ngày neo (YYYY-MM-DD)")
    run_parser.add_argument("--alphas", default="docs/engine-parity/alphas.yaml", help="Đường dẫn file sổ alpha")
    run_parser.add_argument("--out", default=None, help="Thư mục ghi kết quả (mặc định docs/engine-parity/runs)")
    run_parser.set_defaults(func=cmd_run)

    ingest_parser = subparsers.add_parser("ingest", help="Đọc kết quả BRAIN từ HAR hoặc file yaml thủ công")
    ingest_parser.add_argument("--round", type=int, required=True, help="Số thứ tự round (ví dụ 1)")
    ingest_parser.add_argument("--har", action="extend", nargs="+", default=None, help="Một hoặc nhiều đường dẫn file HAR")
    ingest_parser.add_argument("--manual", default=None, help="File YAML nhập tay")
    ingest_parser.add_argument("--alphas", default="docs/engine-parity/alphas.yaml", help="Đường dẫn file sổ alpha")
    ingest_parser.add_argument("--out", default=None, help="Thư mục gốc kết quả (mặc định docs/engine-parity/runs)")
    ingest_parser.set_defaults(func=cmd_ingest)

    compare_parser = subparsers.add_parser("compare", help="So sánh kết quả giữa engine ta và BRAIN")
    compare_parser.add_argument("--round", type=int, required=True, help="Số thứ tự round (ví dụ 1)")
    compare_parser.add_argument("--label", default="current", help="Nhãn trạng thái code (mặc định: current)")
    compare_parser.add_argument("--alphas", default="docs/engine-parity/alphas.yaml", help="Đường dẫn file sổ alpha")
    compare_parser.add_argument("--out", default=None, help="Thư mục gốc kết quả (mặc định docs/engine-parity/runs)")
    compare_parser.set_defaults(func=cmd_compare)

    args = parser.parse_args()
    exit_code = args.func(args)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
