from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PRODUCT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "product"
TEXT = (PRODUCT / "std_pd_share_count_observation.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((PRODUCT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_pd_share_count_observation"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_model_reads_quarterly_fundamentals_through_the_shared_rows_macro() -> None:
    assert "sharadar_fundamentals_rows(['ARQ'], with_split_factor=true)" in TEXT
    assert "symbol" not in TEXT


def test_float_shares_is_gone() -> None:
    assert "float_shares" not in TEXT
    assert "float_shares" not in COLUMNS


def test_shares_are_converted_with_the_factor_at_the_filing_date() -> None:
    assert "to_raw_basis('sharesbas', 'share_count', 'filing_close', 'filing_closeunadj')" in TEXT
    assert "as bigint) as outstanding_shares" in TEXT


def test_filing_date_is_part_of_the_chain_key_and_collisions_are_resolved() -> None:
    assert "key_cols=['reporting_security_id', 'observation_date', 'filing_date']" in TEXT
    assert "first_known_from_expr='filing_date'" in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT
    assert "partition by reporting_security_id, observation_date, known_from" in TEXT
    assert "order by filing_date desc, source_run_date desc" in TEXT


def test_schema_key_and_foreign_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["reporting_security_id", "observation_date", "known_from"] in combos
    rel = next(
        t["relationships"] for t in COLUMNS["reporting_security_id"]["data_tests"]
        if isinstance(t, dict) and "relationships" in t
    )
    assert "std_pd_security" in rel["to"]
