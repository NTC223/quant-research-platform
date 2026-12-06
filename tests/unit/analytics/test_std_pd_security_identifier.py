from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PRODUCT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "product"
TEXT = (PRODUCT / "std_pd_security_identifier.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((PRODUCT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_pd_security_identifier"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_all_four_schemes_are_built() -> None:
    for scheme in ("sharadar_permaticker", "composite_figi", "cusip", "ticker"):
        assert f"'{scheme}' as scheme" in TEXT, scheme


def test_security_id_is_joined_not_reminted() -> None:
    assert "sharadar:permaticker:" not in TEXT
    assert "ref('std_pd_security')" in TEXT


def test_cusips_are_split_on_whitespace_and_blanks_dropped() -> None:
    assert "explode(split(trim(cusips), '\\\\s+'))" in TEXT
    assert "nullif(trim(figi), '') is not null" in TEXT


def test_ticker_scheme_takes_its_validity_from_the_listing() -> None:
    assert "ref('std_ar_listing')" in TEXT


def test_schema_key_and_accepted_values() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "scheme", "identifier_value", "valid_from"] in combos
    schemes = next(t["accepted_values"]["values"] for t in COLUMNS["scheme"]["data_tests"] if isinstance(t, dict))
    assert sorted(schemes) == ["composite_figi", "cusip", "sharadar_permaticker", "ticker"]
    basis = next(t["accepted_values"]["values"] for t in COLUMNS["valid_from_basis"]["data_tests"] if isinstance(t, dict))
    assert sorted(basis) == ["assumed_since_ipo", "business_date", "current_ticker_after_listing", "first_seen_in_tickers"]
