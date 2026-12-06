from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
SOURCES = yaml.safe_load((ROOT / "analytics/dbt/models/sources/raw.yml").read_text(encoding="utf-8"))
TABLES = {table["name"]: table for table in SOURCES["sources"][0]["tables"]}


def _contract_datasets(source: str) -> set[str]:
    return {
        yaml.safe_load(path.read_text(encoding="utf-8"))["dataset"]
        for path in (ROOT / "contracts" / "raw" / source).glob("*.schema.yaml")
    }


def _not_null_columns(table: dict) -> set[str]:
    return {col["name"] for col in table.get("columns", []) if "not_null" in col.get("data_tests", [])}


def test_every_sharadar_and_fred_contract_is_a_dbt_source() -> None:
    expected = _contract_datasets("sharadar") | _contract_datasets("fred")
    assert len(expected) == 11
    assert expected <= set(TABLES)


def test_sharadar_sources_guard_the_current_version_columns() -> None:
    for name in sorted(_contract_datasets("sharadar")):
        assert {"valid_from_run", "permaticker", "requested_at"} <= _not_null_columns(TABLES[name]), name
        all_cols = {col["name"] for col in TABLES[name].get("columns", [])}
        assert "run_date" not in all_cols, f"{name} không được còn cột run_date"


