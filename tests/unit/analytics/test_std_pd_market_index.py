from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PRODUCT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "product"
TEXT = (PRODUCT / "std_pd_market_index.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((PRODUCT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_pd_market_index"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_the_index_list_is_a_declared_constant() -> None:
    assert "'SP500' as index_symbol" in TEXT
    assert "'S&P 500' as entity_name" in TEXT
    assert "source(" not in TEXT and "raw_" not in TEXT


def test_the_normalized_key_fence_still_holds() -> None:
    assert "upper(trim(entity_name)) as entity_name_key" in TEXT
    assert "partition by entity_name_key" in TEXT


def test_schema_declares_both_keys() -> None:
    assert set(COLUMNS["index_symbol"]["data_tests"]) == {"not_null", "unique"}
    assert set(COLUMNS["entity_name_key"]["data_tests"]) == {"not_null", "unique"}
    assert "symbol" not in COLUMNS
