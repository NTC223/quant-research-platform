from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PRODUCT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "product"
TEXT = (PRODUCT / "std_pd_security.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((PRODUCT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_pd_security"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_model_reads_all_tickers_with_table_priority() -> None:
    assert "source('raw', 'raw_sharadar_tickers')" in TEXT
    assert "when 'SEP' then 1" in TEXT
    assert "when 'SFP' then 2" in TEXT


def test_security_id_is_minted_with_the_spec_formula() -> None:
    assert "{{ sharadar_security_id('t.permaticker') }} as security_id" in TEXT


def test_current_version_uses_the_shared_ordering() -> None:
    assert "{{ sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table']) }}" in TEXT


def test_a_security_without_a_cik_is_its_own_company() -> None:
    assert "concat('NOCIK-', security_id)" in TEXT


def test_schema_declares_the_key_and_the_flags() -> None:
    assert set(COLUMNS["security_id"]["data_tests"]) == {"not_null", "unique"}
    for name in ("cik", "is_primary_class"):
        assert "not_null" in COLUMNS[name]["data_tests"], name
    assert set(COLUMNS) == {
        "security_id", "cik", "security_name", "issuer_category", "is_primary_class",
        "is_delisted", "price_currency", "first_price_date", "last_price_date", "first_quarter",
    }
