from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
STANDARDIZE = ROOT / "analytics" / "dbt" / "models" / "standardize"
ENTITY_TEXT = (STANDARDIZE / "involved_party" / "std_ip_legal_entity.sql").read_text(encoding="utf-8")
VERSION_TEXT = (STANDARDIZE / "involved_party" / "std_ip_legal_entity_version.sql").read_text(encoding="utf-8")
SCHEMA = yaml.safe_load((STANDARDIZE / "involved_party" / "schema.yml").read_text(encoding="utf-8"))["models"]
ENTITY_MODEL = next(m for m in SCHEMA if m["name"] == "std_ip_legal_entity")
VERSION_MODEL = next(m for m in SCHEMA if m["name"] == "std_ip_legal_entity_version")
ENTITY_COLUMNS = {c["name"]: c for c in ENTITY_MODEL["columns"]}
VERSION_COLUMNS = {c["name"]: c for c in VERSION_MODEL["columns"]}


def test_entity_model_and_schema() -> None:
    assert "ref('std_ip_legal_entity_version')" in ENTITY_TEXT
    assert "select distinct" in ENTITY_TEXT
    assert set(ENTITY_COLUMNS["cik"]["data_tests"]) == {"not_null", "unique"}


def test_model_reads_every_tickers_snapshot_not_only_the_current_one() -> None:
    assert "source('raw', 'raw_sharadar_tickers')" in VERSION_TEXT
    assert "sharadar_versions" in VERSION_TEXT
    assert "partition by cik, run_date" in VERSION_TEXT


def test_cik_comes_from_the_security_table() -> None:
    assert "ref('std_pd_security_identifier')" in VERSION_TEXT
    assert "ref('std_pd_security')" in VERSION_TEXT
    assert "CIK=" not in VERSION_TEXT and "NOCIK" not in VERSION_TEXT


def test_attributes_come_from_the_primary_class() -> None:
    assert "case when is_primary_class then 0 else 1 end, permaticker" in VERSION_TEXT


def test_country_is_parsed_from_the_tail_of_location() -> None:
    assert "regexp_extract(location, '([^;]+)$', 1)" in VERSION_TEXT
    assert "'U.S.A' then 'US'" in VERSION_TEXT
    assert "ref('std_lo_country')" in VERSION_TEXT


def test_first_version_is_anchored_to_the_first_price_date_as_an_assumption() -> None:
    assert "first_known_from_expr='first_price_date'" in VERSION_TEXT
    assert "first_known_from_basis_label='assumed_since_ipo'" in VERSION_TEXT
    assert "first_known_from_is_system_time=true" not in VERSION_TEXT


def test_group_keys_are_normalized_like_their_parents() -> None:
    assert "upper(trim(sector)) as sector_key" in VERSION_TEXT
    assert "upper(trim(industry)) as industry_key" in VERSION_TEXT


def test_schema_key_fks_and_basis() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in VERSION_MODEL.get("data_tests", []) if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["cik", "valid_from", "known_from"] in combos

    def fk(column: str) -> dict:
        return next(t["relationships"] for t in VERSION_COLUMNS[column]["data_tests"] if isinstance(t, dict) and "relationships" in t)

    assert fk("country_code") == {"to": "ref('std_lo_country')", "field": "country_code"}
    assert fk("sector_key") == {"to": "ref('std_gr_sector')", "field": "sector_key"}
    assert fk("industry_key") == {"to": "ref('std_gr_industry')", "field": "industry_key"}
    basis = next(t["accepted_values"]["values"] for t in VERSION_COLUMNS["known_from_basis"]["data_tests"] if isinstance(t, dict))
    assert sorted(basis) == ["assumed_since_ipo", "business_date", "system_time"]
