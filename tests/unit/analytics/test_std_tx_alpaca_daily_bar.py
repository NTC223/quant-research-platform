from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODEL_PATH = ROOT / "analytics/dbt/models/standardize/transaction/std_tx_alpaca_daily_bar.sql"


def test_std_tx_daily_vwap_bar_is_removed() -> None:
    old_file = ROOT / "analytics/dbt/models/standardize/transaction/std_tx_daily_vwap_bar.sql"
    assert not old_file.exists()


def test_reads_raw_alpaca_scd2_current_version() -> None:
    assert MODEL_PATH.exists(), f"Model file not found: {MODEL_PATH}"
    model = MODEL_PATH.read_text(encoding="utf-8")
    assert "source('raw', 'raw_alpaca_daily_bars')" in model
    assert "valid_to_run is null" in model
    assert "valid_from_run as source_run_date" in model


def test_no_legacy_order_by_or_row_number_on_run_date() -> None:
    assert MODEL_PATH.exists()
    model = MODEL_PATH.read_text(encoding="utf-8")
    assert "sharadar_order_by" not in model
    assert "order by run_date desc" not in model


def test_price_sanity_filters_preserved() -> None:
    assert MODEL_PATH.exists()
    model = MODEL_PATH.read_text(encoding="utf-8")
    assert "raw_close is not null and raw_close > 0" in model
    assert "raw_vwap is not null and raw_vwap > 0" in model
    assert "(raw_vwap / raw_close) between 0.5 and 2.0" in model


def test_target_erd_columns_exposed() -> None:
    assert MODEL_PATH.exists()
    model = MODEL_PATH.read_text(encoding="utf-8")
    for col in (
        "security_id",
        "trade_date",
        "vendor_symbol",
        "raw_open",
        "raw_high",
        "raw_low",
        "raw_close",
        "raw_volume",
        "raw_vwap",
        "trade_count",
        "source_run_date",
        "known_from",
        "known_from_basis",
    ):
        assert col in model, f"Column '{col}' missing from model"


def test_catalog_guard_has_no_gap_exemption() -> None:
    from packages.common import catalog_curated_guard
    assert not hasattr(catalog_curated_guard, "documented_gaps")
    assert not hasattr(catalog_curated_guard, "_in_scope_gap_fields")
    assert not hasattr(catalog_curated_guard, "_deferred_fields")


def test_num_trades_points_to_vwap_mart() -> None:
    from alpha_dsl.yaml_catalog import load_catalog_dir
    catalog = load_catalog_dir(ROOT / "configs" / "fields")
    spec = catalog.specs()["num_trades"]
    assert spec.mart == "curated_fields_vwap_daily"
    assert spec.mart_column == "num_trades"
