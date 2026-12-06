from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
TEXT = (DBT / "macros" / "std_fundamentals_model.sql").read_text(encoding="utf-8")
FUNDAMENTALS_MODELS = sorted(
    path for path in (DBT / "models" / "standardize").rglob("std_*.sql")
    if "std_fundamentals_model(" in path.read_text(encoding="utf-8")
)


def test_rows_macro_composes_the_shared_building_blocks() -> None:
    assert "sharadar_versions(source('raw', 'raw_sharadar_fundamentals'))" in TEXT
    assert "resolve_permaticker('_sfr_src', 'SF1')" in TEXT
    assert "resolve_sharadar_ticker" not in TEXT


def test_only_as_reported_dimensions_are_read() -> None:
    assert "dimension in (" in TEXT
    for forbidden in ("'ART'", "'MRQ'", "'MRY'", "'MRT'"):
        assert forbidden not in TEXT


def test_backfilled_rows_need_all_three_conditions() -> None:
    assert "mine.reportperiod < mine.first_price_date" in TEXT
    assert "sib.cik = mine.cik" in TEXT
    assert "sib.security_id <> mine.security_id" in TEXT
    assert "mine.reportperiod between sib.first_price_date and coalesce(sib.last_price_date, date '9999-12-31')" in TEXT
    assert "sib.dimension = mine.dimension" in TEXT
    assert "sib.reportperiod = mine.reportperiod" in TEXT
    assert "left anti join _sfr_backfilled" in TEXT


def test_rows_filed_before_period_end_are_dropped() -> None:
    src = TEXT.split("_sfr_src as (")[1].split("resolve_permaticker")[0]
    lines = [line.strip() for line in src.splitlines() if not line.strip().startswith("--")]
    assert "and date >= reportperiod" in lines


def test_filing_date_is_part_of_the_chain_key() -> None:
    assert "key_cols=['reporting_security_id', 'fiscal_year', 'period', 'filing_date']" in TEXT
    assert "first_known_from_expr='filing_date'" in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT


def test_every_mapped_column_is_fingerprinted() -> None:
    assert "fingerprint_cols=_sfm_fingerprint" in TEXT
    assert "{%- for name in columns %}" in TEXT
    assert "{%- for name in raw_basis %}" in TEXT


def test_collisions_after_rounding_keep_the_later_filing() -> None:
    assert "partition by reporting_security_id, fiscal_year, period, known_from" in TEXT
    assert "order by filing_date desc, source_run_date desc" in TEXT


def test_fiscal_year_and_period_come_from_fiscalperiod() -> None:
    assert "cast(split(fiscalperiod, '-')[0] as int) as fiscal_year" in TEXT
    assert "split(fiscalperiod, '-')[1] as period" in TEXT


def test_no_anonymous_subquery() -> None:
    assert "from (" not in TEXT
    assert "join (" not in TEXT


def test_fundamentals_models_contain_only_config_and_the_macro_call() -> None:
    for path in FUNDAMENTALS_MODELS:
        text = path.read_text(encoding="utf-8")
        assert text.count("{{") == 2, f"{path.name}: chỉ được có khối config và một lời gọi macro"
        assert "drop_backfilled" not in text, f"{path.name}: drop_backfilled chỉ dùng để kiểm, không khai trong model"
