from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
TEXT = (DBT / "macros" / "std_simple_model.sql").read_text(encoding="utf-8")
SIMPLE_MODELS = sorted(
    path for path in (DBT / "models" / "standardize").rglob("std_*.sql")
    if "std_simple_model(" in path.read_text(encoding="utf-8")
)


def test_macro_composes_the_shared_building_blocks() -> None:
    assert "sharadar_versions(source('raw', source_table))" in TEXT
    assert "resolve_permaticker('_ssm_src', resolve)" in TEXT
    assert "bitemporal_version_chain(" in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT
    assert "resolve_window" not in TEXT


def test_every_non_key_column_is_fingerprinted() -> None:
    assert "{%- if name not in key_cols %}" in TEXT
    assert "fingerprint_cols=_ssm_fingerprint" in TEXT


def test_simple_models_contain_only_config_and_the_macro_call() -> None:
    assert len(SIMPLE_MODELS) >= 2
    for path in SIMPLE_MODELS:
        text = path.read_text(encoding="utf-8")
        assert text.count("{{") == 2, f"{path.name}: chỉ được có khối config và một lời gọi macro"
        assert "select" not in text.lower().split("std_simple_model(")[0].split("}}")[-1], path.name
