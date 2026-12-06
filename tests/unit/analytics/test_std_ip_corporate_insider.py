from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
INVOLVED_PARTY = ROOT / "analytics" / "dbt" / "models" / "standardize" / "involved_party"
TEXT = (INVOLVED_PARTY / "std_ip_corporate_insider.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((INVOLVED_PARTY / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ip_corporate_insider"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_dimension_is_derived_from_raw_sharadar_insiders() -> None:
    assert "source('raw', 'raw_sharadar_insiders')" in TEXT
    assert "concat('I', upper(substring(sha2(upper(trim(ownername)), 256), 1, 15)))" in TEXT
    assert "group by insider_key" in TEXT
    assert "where false" not in TEXT.lower()


def test_schema_key() -> None:
    assert set(COLUMNS["insider_key"]["data_tests"]) == {"not_null", "unique"}
    assert "reporting_cik" not in COLUMNS
