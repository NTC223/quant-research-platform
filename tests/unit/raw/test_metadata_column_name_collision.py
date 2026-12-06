from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "contracts" / "raw"


def test_no_contract_column_collides_with_a_metadata_column() -> None:
    collisions = {}
    for path in sorted(CONTRACTS.glob("*/*.schema.yaml")):
        contract = yaml.safe_load(path.read_text(encoding="utf-8"))
        column_names = [c["name"] for c in contract.get("columns", [])]
        metadata_names = {c["name"] for c in contract.get("metadata_columns", [])}
        clash = sorted(set(column_names) & metadata_names)
        if clash:
            collisions[path.name] = clash

    assert collisions == {}, f"cột contract trùng tên metadata column: {collisions}"


def test_no_contract_has_duplicate_column_names() -> None:
    duplicates = {}
    for path in sorted(CONTRACTS.glob("*/*.schema.yaml")):
        contract = yaml.safe_load(path.read_text(encoding="utf-8"))
        names = [c["name"] for c in contract.get("columns", [])]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            duplicates[path.name] = dupes

    assert duplicates == {}, f"contract có cột trùng tên: {duplicates}"
