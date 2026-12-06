from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"

MINT_MARKER = "sharadar:permaticker:"
TICKERS_READERS = {
    "std_pd_security.sql", "std_ar_listing.sql", "std_ip_legal_entity_version.sql",
    "std_lo_exchange_venue.sql", "std_gr_sector.sql", "std_gr_industry.sql",
    "std_pd_security_identifier.sql",
}
TICKERS_MACROS = {"resolve_permaticker.sql", "sharadar_first_seen.sql"}


def test_tickers_table_is_read_only_by_the_identity_models() -> None:
    readers = {
        path.name
        for path in (DBT / "models").rglob("*.sql")
        if "'raw_sharadar_tickers'" in path.read_text(encoding="utf-8")
    }
    assert readers <= TICKERS_READERS, sorted(readers - TICKERS_READERS)
    macro_readers = {
        path.name
        for path in (DBT / "macros").rglob("*.sql")
        if "'raw_sharadar_tickers'" in path.read_text(encoding="utf-8")
    }
    assert macro_readers <= TICKERS_MACROS, sorted(macro_readers - TICKERS_MACROS)
