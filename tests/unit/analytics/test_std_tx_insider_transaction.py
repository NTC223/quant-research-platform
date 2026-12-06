from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
TRANSACTION = ROOT / "analytics" / "dbt" / "models" / "standardize" / "transaction"
TEXT = (TRANSACTION / "std_tx_insider_transaction.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((TRANSACTION / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_tx_insider_transaction"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_model_is_one_declarative_call() -> None:
    assert TEXT.count("{{") == 2, "chỉ được có khối config và một lời gọi macro"
    assert "std_simple_model(" in TEXT
    assert "source_table='raw_sharadar_insiders'" in TEXT
    assert "natural_key=['ticker', 'date', 'formtype', 'ownername', 'rownum']" in TEXT
    assert "where false" not in TEXT.lower()


def test_known_from_is_the_filing_date_not_the_transaction_date() -> None:
    assert "known_from_expr='filing_date'" in TEXT
    assert "'filing_date': 'date'" in TEXT
    assert "resolve='SEP'" in TEXT
    assert "resolve_window" not in TEXT


def test_key_follows_the_spec() -> None:
    assert "key_cols=['security_id', 'filing_date', 'form_type', 'insider_key', 'row_number']" in TEXT
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "filing_date", "form_type", "insider_key", "row_number", "known_from"] in combos


def test_amounts_stay_as_filed() -> None:
    assert "to_raw_basis" not in TEXT
    assert "'transaction_price_per_share': 'transactionpricepershare'" in TEXT
    assert "'transaction_shares': 'transactionshares'" in TEXT


def test_insider_key_is_derived_from_the_normalized_owner_name() -> None:
    assert "concat('I', upper(substring(sha2(upper(trim(ownername)), 256), 1, 15)))" in TEXT
    rel = next(t["relationships"] for t in COLUMNS["insider_key"]["data_tests"] if isinstance(t, dict) and "relationships" in t)
    assert "std_ip_corporate_insider" in rel["to"]


def test_security_ad_code_is_constrained_to_the_six_measured_values() -> None:
    column = COLUMNS["security_ad_code"]
    assert "not_null" in column["data_tests"]
    accepted = next(t["accepted_values"]["values"] for t in column["data_tests"] if isinstance(t, dict))
    assert sorted(accepted) == ["D", "DA", "DD", "N", "NA", "ND"]

