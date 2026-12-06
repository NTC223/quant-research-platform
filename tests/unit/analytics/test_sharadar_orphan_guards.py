from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
MACRO = (DBT / "macros" / "sharadar_orphan_breakdown.sql").read_text(encoding="utf-8")
RATE_TEST = (DBT / "tests" / "assert_sharadar_orphan_rate.sql").read_text(encoding="utf-8")
ACTION_TEST = (DBT / "tests" / "assert_every_action_type_is_classified.sql").read_text(encoding="utf-8")
STANDARDIZE = "\n".join(
    path.read_text(encoding="utf-8") for path in sorted((DBT / "models" / "standardize").rglob("std_*.sql"))
)

FACT_TABLES = ["stocks", "daily", "fundamentals", "actions", "events", "insiders", "sp500", "holdings_ticker"]

MAPPED = [
    "dividend", "split", "spinoff", "spinoffdividend", "tickerchangefrom", "tickerchangeto",
    "exchangefrom", "exchangeto", "listed", "delisted", "regulatorydelisting", "voluntarydelisting",
    "bankruptcyliquidation", "acquisitionby", "mergerfrom",
]
SKIPPED = [
    "acquisitionof", "relation", "namechangefrom", "namechangeto", "mergerto", "spunofffrom",
    "adrratiosplit", "acquisitioncash", "acquisitionstock", "acquisitionelectcash",
    "acquisitionelectstock", "spacunitseparation", "spacmerger", "sicchangefrom", "sicchangeto",
    "initiated",
    "acquisitioncashusd", "acquisitioncashcad", "acquisitioncasheur", "acquisitioncommon",
    "acquisitionelectcashusd", "acquisitionelectcommon", "acquisitiondistributionstock",
    "acquisitiondistributioncashusd", "reorganizationfrom", "reorganizationto",
    "reorganizationpostsplitcommon",
]


def test_breakdown_covers_every_fact_table() -> None:
    for name in FACT_TABLES:
        assert f"'name': '{name}'" in MACRO, name


def test_three_causes_are_counted_separately() -> None:
    for column in ("as not_in_tickers", "as outside_source_table", "as outside_window"):
        assert column in MACRO, column


def test_only_the_true_orphan_rate_has_a_threshold() -> None:
    assert "where not_in_tickers_rate > threshold" in RATE_TEST
    assert "outside_window >" not in RATE_TEST and "outside_source_table >" not in RATE_TEST
    assert "severity='warn'" in RATE_TEST


def test_holdings_has_its_own_baseline() -> None:
    assert "'name': 'holdings_ticker'" in MACRO
    assert "'threshold': 0.22" in MACRO
    assert MACRO.count("'threshold': 0.01") == 7


def test_the_guard_does_not_go_through_the_resolver_it_guards() -> None:
    assert "resolve_sharadar_ticker(" not in MACRO


def test_no_anonymous_subquery_in_the_macro() -> None:
    assert "from (" not in MACRO
    assert "join (" not in MACRO


def test_every_known_action_type_is_classified_exactly_once() -> None:
    assert not set(MAPPED) & set(SKIPPED)
    for action in MAPPED + SKIPPED:
        assert ACTION_TEST.count(f"'{action}'") == 1, action


def test_every_mapped_action_is_actually_read_by_a_model() -> None:
    for action in MAPPED:
        assert f"'{action}'" in STANDARDIZE, action


VANISHED_TEST = DBT / "tests" / "assert_every_security_is_in_the_latest_tickers_load.sql"


def test_vanished_security_guard_warns_and_reads_tickers_independently() -> None:
    text = VANISHED_TEST.read_text(encoding="utf-8")
    assert "severity='warn'" in text
    assert "source('raw', 'raw_sharadar_tickers')" in text
    assert "ref('std_pd_security_identifier')" in text
    assert "scheme = 'sharadar_permaticker'" in text
    assert "left anti join" in text
    assert "resolve_sharadar_ticker(" not in text
    assert "from (" not in text and "join (" not in text

