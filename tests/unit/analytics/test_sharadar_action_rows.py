from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
TEXT = (DBT / "macros" / "sharadar_action_rows.sql").read_text(encoding="utf-8")
EVENT_MODELS = sorted(
    path for path in (DBT / "models" / "standardize").rglob("std_*.sql")
    if "sharadar_action_rows(" in path.read_text(encoding="utf-8")
)


def test_live_rows_use_the_full_contract_key() -> None:
    assert "sharadar_versions(source('raw', 'raw_sharadar_actions'))" in TEXT


def test_na_and_blank_counterparties_become_null() -> None:
    assert "nullif(nullif(trim(contraticker), ''), 'N/A') as contra_symbol" in TEXT
    assert "nullif(nullif(trim(contraname), ''), 'N/A') as contra_name" in TEXT


def test_identity_goes_through_the_resolver_with_the_price_window() -> None:
    assert "resolve_permaticker('_sar_src', ['SEP', 'SFP', 'SF3B', 'SF2', 'SF1'])" in TEXT
    assert "_rpm_resolved" in TEXT
    assert "resolve_sharadar_ticker" not in TEXT


def test_no_anonymous_subquery() -> None:
    assert "from (" not in TEXT
    assert "join (" not in TEXT


def test_no_event_model_reads_actions_directly() -> None:
    for path in EVENT_MODELS:
        text = path.read_text(encoding="utf-8")
        assert "raw_sharadar_actions" not in text, f"{path.name}: đọc actions qua sharadar_action_rows"
