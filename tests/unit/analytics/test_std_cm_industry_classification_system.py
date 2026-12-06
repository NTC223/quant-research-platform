from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
MODEL = ROOT / "analytics" / "dbt" / "models" / "standardize" / "common" / "std_cm_industry_classification_system.sql"
SCHEMA = ROOT / "analytics" / "dbt" / "models" / "standardize" / "common" / "schema.yml"


def test_dimension_no_longer_bootstraps_from_the_table_that_references_it() -> None:
    text = MODEL.read_text(encoding="utf-8")
    assert "std_ip_legal_entity" not in text
    assert "seed_sic_code" in text


def test_schema_declares_pk_tests() -> None:
    doc = yaml.safe_load(SCHEMA.read_text(encoding="utf-8"))
    model = next(m for m in doc["models"] if m["name"] == "std_cm_industry_classification_system")
    column = next(c for c in model["columns"] if c["name"] == "sic_code")
    assert set(column["data_tests"]) == {"not_null", "unique"}
