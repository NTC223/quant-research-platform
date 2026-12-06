from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
TRANSACTION = ROOT / "analytics" / "dbt" / "models" / "standardize" / "transaction"
TEXT = (TRANSACTION / "std_tx_daily_price_bar.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((TRANSACTION / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_tx_daily_price_bar"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_model_reads_sharadar_stocks_through_the_shared_macros() -> None:
    assert "sharadar_versions(source('raw', 'raw_sharadar_stocks'))" in TEXT
    assert "sharadar_versions(source('raw', 'raw_sharadar_funds'))" in TEXT
    assert "resolve_permaticker('stocks_src', ['SEP', 'SFP'])" in TEXT
    assert "'raw_sharadar_tickers'" not in TEXT


def test_prices_are_stored_on_the_raw_basis() -> None:
    for column in ("open", "high", "low"):
        assert f"{{{{ to_raw_basis('split_adj_{column}', 'per_share') }}}} as raw_{column}" in TEXT
    assert "raw_close as raw_close" in TEXT
    assert "cast({{ to_raw_basis('split_adj_volume', 'share_count') }} as bigint) as raw_volume" in TEXT
    assert "close as vendor_adjusted_close" in TEXT


def test_raw_basis_is_computed_before_the_version_chain() -> None:
    assert TEXT.index("to_raw_basis('split_adj_open'") < TEXT.index("{{ bitemporal_version_chain(")
    assert "source_cte='price_src'" in TEXT


def test_chain_uses_the_sharadar_ordering_and_no_calendar_rounding() -> None:
    assert "order_by=sharadar_order_by()" not in TEXT
    assert "round_to_trading_day" not in TEXT
    assert "publication=var('publication')['sharadar.stocks']" in TEXT


def test_schema_key_and_fk() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "trade_date", "known_from"] in combos
    fk = next(t["relationships"] for t in COLUMNS["security_id"]["data_tests"] if isinstance(t, dict))
    assert fk == {"to": "ref('std_pd_security')", "field": "security_id"}

