import json
from pathlib import Path
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "tests" / "metadata" / "fixtures" / "raw_catalog_columns.json"
CONTRACTS_DIR = ROOT / "contracts" / "raw"

SCD2_TARGET_ONLY_COLUMNS = {"permaticker", "attr_hash", "load_mode", "valid_from_run", "valid_to_run"}


def load_fixture() -> dict[str, list[list[str]]]:
    with FIXTURE_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_contracts() -> list[dict]:
    contracts = []
    for path in sorted(CONTRACTS_DIR.glob("*/*.schema.yaml")):
        with path.open("r", encoding="utf-8") as f:
            c = yaml.safe_load(f)
            c["_path"] = path
            contracts.append(c)
    return contracts


CATALOG_FIXTURE = load_fixture()
ALL_CONTRACTS = load_contracts()


@pytest.mark.parametrize("contract", ALL_CONTRACTS, ids=lambda c: c["dataset"])
def test_contract_columns_match_catalog_fixture(contract: dict) -> None:
    target_table = contract["target_table"].split(".")[-1]
    assert target_table in CATALOG_FIXTURE, f"Bảng {target_table} không có trong fixture catalog"

    fixture_columns = {col_info[0] for col_info in CATALOG_FIXTURE[target_table]}

    if target_table in ("raw_sharadar_stocks", "raw_sharadar_funds"):
        fixture_columns = {("split_adj_volume" if col == "volume" else col) for col in fixture_columns}

    contract_columns = {c["name"] for c in contract.get("columns", [])} | {
        c["name"] for c in contract.get("metadata_columns", [])
    }

    assert contract_columns == fixture_columns, (
        f"{target_table}: tập cột contract không khớp catalog fixture.\n"
        f"Thiếu trong contract: {sorted(fixture_columns - contract_columns)}\n"
        f"Thừa trong contract: {sorted(contract_columns - fixture_columns)}"
    )


@pytest.mark.parametrize(
    "contract",
    [c for c in ALL_CONTRACTS if (c.get("resolve") or c.get("scd2", {}).get("resolve"))],
    ids=lambda c: f"{c['dataset']}__unresolved",
)
def test_unresolved_columns_match_catalog_fixture(contract: dict) -> None:
    target_table = contract["target_table"].split(".")[-1]
    unresolved_table = f"{target_table}__unresolved"
    assert unresolved_table in CATALOG_FIXTURE, f"Bảng {unresolved_table} không có trong fixture catalog"

    fixture_columns = {col_info[0] for col_info in CATALOG_FIXTURE[unresolved_table]}

    if unresolved_table in ("raw_sharadar_stocks__unresolved", "raw_sharadar_funds__unresolved"):
        fixture_columns = {("split_adj_volume" if col == "volume" else col) for col in fixture_columns}

    contract_columns = {c["name"] for c in contract.get("columns", [])} | {
        c["name"] for c in contract.get("metadata_columns", [])
    }
    expected_unresolved_columns = (contract_columns | {"reason", "run_date"}) - SCD2_TARGET_ONLY_COLUMNS

    assert expected_unresolved_columns == fixture_columns, (
        f"{unresolved_table}: tập cột unresolved không khớp catalog fixture.\n"
        f"Thiếu trong contract/unresolved: {sorted(fixture_columns - expected_unresolved_columns)}\n"
        f"Thừa trong contract/unresolved: {sorted(expected_unresolved_columns - fixture_columns)}"
    )
