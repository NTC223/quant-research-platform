from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
GROUP = ROOT / "analytics" / "dbt" / "models" / "standardize" / "group"
TEXT = (GROUP / "std_gr_sector.sql").read_text(encoding="utf-8")


def test_model_reads_current_sharadar_tickers() -> None:
    assert "source('raw', 'raw_sharadar_tickers')" in TEXT
    assert "source_table = 'SEP'" in TEXT
    assert "{{ sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table']) }}" in TEXT


def test_blank_sector_is_not_a_sector() -> None:
    assert "nullif(trim(sector), '') is not null" in TEXT


def test_schema_declares_pk_tests() -> None:
    doc = yaml.safe_load((GROUP / "schema.yml").read_text(encoding="utf-8"))
    model = next(m for m in doc["models"] if m["name"] == "std_gr_sector")
    column = next(c for c in model["columns"] if c["name"] == "sector")
    assert set(column["data_tests"]) == {"not_null", "unique"}
