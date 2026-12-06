from __future__ import annotations

import sys
from pathlib import Path

import yaml

from alpha_dsl.yaml_catalog import load_catalog_dir

ROOT = Path(__file__).resolve().parents[3]
FIELDS_DIR = ROOT / "configs" / "fields"
MAPPING = ROOT / "configs" / "wq" / "wq_mapping.yaml"
STATUSES = {"identical", "approx", "none", "unverified"}
KEYS = {"name", "wq_id", "wq_title", "wq_dataset", "status", "note", "evidence"}


def load_mappings(path: Path = MAPPING) -> list[dict]:
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("mappings", [])


def check(mappings: list[dict], catalog_names: set[str]) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for m in mappings:
        name = m.get("name")
        if missing := KEYS - set(m):
            errors.append(f"{name}: thiếu khoá {sorted(missing)}")
        if name not in catalog_names:
            errors.append(f"{name}: không có trong catalog")
        if name in seen:
            errors.append(f"{name}: trùng mục")
        seen.add(name)
        status = m.get("status")
        if status not in STATUSES:
            errors.append(f"{name}: status {status!r} không hợp lệ")
        if m.get("wq_id") is None and status in {"identical", "approx"}:
            errors.append(f"{name}: status {status} nhưng wq_id null")
        if status == "none" and m.get("wq_id") is not None:
            errors.append(f"{name}: status none nhưng có wq_id")
    return errors


def unmapped(mappings: list[dict], catalog_names: set[str]) -> list[str]:
    return sorted(catalog_names - {m.get("name") for m in mappings})


def main() -> int:
    names = load_catalog_dir(FIELDS_DIR).names()
    mappings = load_mappings()
    errors = check(mappings, names)
    for e in errors:
        print(f"LỖI  {e}")
    rest = unmapped(mappings, names)
    by_status: dict[str, int] = {}
    for m in mappings:
        by_status[m.get("status")] = by_status.get(m.get("status"), 0) + 1
    print(f"{len(mappings)}/{len(names)} field đã có mục {by_status}; còn {len(rest)} chưa có mục")
    if "-v" in sys.argv:
        print("\n".join(rest))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
