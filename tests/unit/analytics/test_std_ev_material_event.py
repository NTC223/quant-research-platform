from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
EVENT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "event"
TEXT = (EVENT / "std_ev_material_event.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((EVENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ev_material_event"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_identity_uses_the_filing_window() -> None:
    assert "sharadar_versions(source('raw', 'raw_sharadar_events'))" in TEXT
    assert "resolve_permaticker('events_src', 'SEP')" in TEXT
    assert "raw_sharadar_tickers" not in TEXT


def test_event_codes_are_split_on_the_pipe() -> None:
    assert "explode(split(r.eventcodes, '[|]'))" in TEXT
    assert "cast(trim(c.code) as int) as event_code" in TEXT


def test_rows_collapse_to_one_per_company_filing_and_code() -> None:
    assert "group by cik, filing_date, event_code, run_date, mode" in TEXT
    assert "key_cols=['cik', 'filing_date', 'event_code']" in TEXT


def test_fingerprint_is_not_empty() -> None:
    assert "fingerprint_cols=['event_code']" in TEXT
    assert "first_known_from_expr='filing_date'" in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT


def test_schema_key_and_foreign_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["cik", "filing_date", "event_code", "known_from"] in combos
    rel = next(t["relationships"] for t in COLUMNS["cik"]["data_tests"] if isinstance(t, dict) and "relationships" in t)
    assert "std_ip_legal_entity" in rel["to"]
