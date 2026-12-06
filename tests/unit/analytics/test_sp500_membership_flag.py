from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
TEXT = (DBT / "macros" / "sp500_membership_flag.sql").read_text(encoding="utf-8")


def test_apply_floors_raises_compiler_error() -> None:
    assert "exceptions.raise_compiler_error" in TEXT
    assert "chưa hỗ trợ, cổng A hoãn" in TEXT


def test_candidates_only_parameter_respected() -> None:
    assert "candidates_only = sp500_cfg.get('candidates_only', true)" in TEXT
    assert "{%- if candidates_only %}" in TEXT


def test_drop_assumed_queries_historical_snapshot_from_raw_sp500() -> None:
    assert "raw_sharadar_sp500" in TEXT
    assert "action = 'historical'" in TEXT
    assert "min(date) as first_snapshot_date" in TEXT
