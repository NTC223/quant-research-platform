from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
MODELS = ROOT / "analytics" / "dbt" / "models" / "standardize"

REQUIRED_FKS = [
    ("involved_party", "std_ip_legal_entity_version", "country_code", "std_lo_country"),
    ("transaction", "std_tx_insider_transaction", "insider_key", "std_ip_corporate_insider"),
    ("arrangement", "std_ar_index_membership", "index_symbol", "std_pd_market_index"),
]


def _column(area: str, model_name: str, column_name: str) -> dict:
    doc = yaml.safe_load((MODELS / area / "schema.yml").read_text(encoding="utf-8"))
    model = next(m for m in doc["models"] if m["name"] == model_name)
    return next(c for c in model["columns"] if c["name"] == column_name)


def test_declared_foreign_keys_exist() -> None:
    for area, model_name, column_name, target in REQUIRED_FKS:
        col = _column(area, model_name, column_name)
        rels = [t for t in col.get("data_tests", []) if isinstance(t, dict) and "relationships" in t]
        assert rels, f"{model_name}.{column_name} thiếu relationships"
        assert rels[0]["relationships"]["to"] == f"ref('{target}')"


def test_exchange_code_relationship_is_paired_with_not_null() -> None:
    test_file = ROOT / "analytics" / "dbt" / "tests" / "assert_priced_listing_has_exchange.sql"
    assert test_file.exists(), "assert_priced_listing_has_exchange.sql không tồn tại"
    text = test_file.read_text(encoding="utf-8")
    assert "exchange_code is null" in text
    assert "first_price_date is not null" in text
