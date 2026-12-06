#!/usr/bin/env python
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from packages.common.run_manifest import discover_manifest_paths, load_manifest, validate_manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect and validate run manifests.")
    parser.add_argument("--root", default="artifacts/run-manifests")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="Validate one file or all manifests under root.")
    validate.add_argument("path", nargs="?")

    listing = subparsers.add_parser("list", help="List run manifest summaries.")
    listing.add_argument("--status", choices=["success", "failed"])
    listing.add_argument("--run-type")
    listing.add_argument("--limit", type=int, default=20)

    show = subparsers.add_parser("show", help="Print one manifest by path or run ID.")
    show.add_argument("identifier")
    return parser.parse_args()


def paths_for_validation(root: Path, path: str | None) -> list[Path]:
    return [Path(path)] if path else discover_manifest_paths(root)


def validate_paths(paths: list[Path]) -> int:
    failures = 0
    if not paths:
        print("Run manifest validation: FAILED")
        print("Errors: no manifest files found")
        return 1
    for path in paths:
        try:
            errors = validate_manifest(load_manifest(path))
        except Exception as exc:
            errors = [f"cannot load JSON: {exc}"]
        if errors:
            failures += 1
            for error in errors:
                print(f"ERROR {path}: {error}")
    print(f"Run manifest validation: {'PASSED' if failures == 0 else 'FAILED'}")
    print(f"Files: {len(paths)}")
    print(f"Errors: {failures}")
    return 1 if failures else 0


def list_manifests(root: Path, status: str | None, run_type: str | None, limit: int) -> int:
    rows = []
    invalid = 0
    for path in discover_manifest_paths(root):
        try:
            data = load_manifest(path)
            if validate_manifest(data):
                invalid += 1
                continue
        except Exception:
            invalid += 1
            continue
        if status and data["status"] != status:
            continue
        if run_type and data["run_type"] != run_type:
            continue
        rows.append((data["started_at"], data, path))
    rows.sort(reverse=True, key=lambda row: row[0])
    print("STATUS  RUN_TYPE       RUN_DATE    DURATION  RUN_ID")
    for _, data, _ in rows[: max(limit, 0)]:
        print(
            f"{data['status']:<7} {data['run_type']:<14} {data['run_date']:<11} "
            f"{data['duration_seconds']:>8.3f}s  {data['run_id']}"
        )
    print(f"Shown: {min(len(rows), max(limit, 0))}; Matched: {len(rows)}; Invalid skipped: {invalid}")
    return 0


def find_manifest(root: Path, identifier: str) -> Path:
    explicit = Path(identifier)
    if explicit.is_file():
        return explicit
    matches = [path for path in discover_manifest_paths(root) if path.stem == identifier]
    if not matches:
        raise ValueError(f"run manifest not found: {identifier}")
    if len(matches) > 1:
        raise ValueError(f"multiple manifests found for run ID: {identifier}")
    return matches[0]


def main() -> None:
    args = parse_args()
    root = Path(args.root)
    if args.command == "validate":
        raise SystemExit(validate_paths(paths_for_validation(root, args.path)))
    if args.command == "list":
        raise SystemExit(list_manifests(root, args.status, args.run_type, args.limit))
    try:
        path = find_manifest(root, args.identifier)
        data = load_manifest(path)
    except Exception as exc:
        raise SystemExit(f"error: {exc}") from None
    print(json.dumps(data, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
