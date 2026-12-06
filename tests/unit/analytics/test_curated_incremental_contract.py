import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CURATED = ROOT / "analytics" / "dbt" / "models" / "curated"

EXPECTED: dict[str, dict] = {
    "__fam_price": {"lookback_rows": 20, "lookback_sessions": 0, "state_columns": ["price_basis_factor", "split_basis_factor"]},
    "curated_universe_membership": {"lookback_rows": 1, "lookback_sessions": "(baskets | map(attribute='window_days') | max if baskets else adv_window) - 1", "state_columns": ["in_top3000", "in_top2000", "in_top1000", "in_top500", "in_top200", "in_topsp500"]},
    "curated_dim_date": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": ["prev_trading_day"]},
    "__spine_daily": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "__fam_vwap": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "__fam_group": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "__fam_fundamental": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "__fam_ratios": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "__fam_ttm": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "__fam_earnings": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "curated_fields_price_daily": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "curated_fields_vwap_daily": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "curated_fields_fundamental_daily": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "curated_fields_group_daily": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "curated_fields_ratios_daily": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "curated_fields_rolling_daily": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "curated_macro_daily": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": []},
    "__fam_benchmark": {"lookback_rows": 1, "lookback_sessions": 0, "state_columns": []},
    "__fam_rolling": {"lookback_rows": 253, "lookback_sessions": 0, "state_columns": []},
    "curated_fact_daily_price": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": [], "partition_col": "trade_date"},
    "curated_fact_alpaca_daily_bar": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": [], "partition_col": "trade_date"},
    "curated_fact_valuation_metric": {"lookback_rows": 0, "lookback_sessions": 0, "state_columns": [], "partition_col": "trade_date"},
}

STAR_INCREMENTAL_FACTS = {
    "curated_fact_daily_price",
    "curated_fact_alpaca_daily_bar",
    "curated_fact_valuation_metric",
}

PARTITION_COLUMNS: dict[str, str] = {
    "curated_fact_daily_price": "trade_date",
    "curated_fact_alpaca_daily_bar": "trade_date",
    "curated_fact_valuation_metric": "trade_date",
}


def _model(name: str) -> str:
    return next(CURATED.rglob(f"{name}.sql")).read_text(encoding="utf-8")


def _set_value(text: str, key: str) -> str:
    match = re.search(r"\{%-?\s*set\s+" + key + r"\s*=\s*(.+?)\s*-?%\}", text)
    assert match, f"thiếu {{% set {key} = ... %}}"
    return match.group(1)


def test_incremental_config():
    for name in EXPECTED:
        if name in STAR_INCREMENTAL_FACTS:
            continue
        text = _model(name)
        for fragment in ("materialized='incremental'", "incremental_strategy='insert_overwrite'",
                         "partition_by=['months(date)']", "on_schema_change='fail'",
                         "lookback_rows=lookback_rows", "lookback_sessions=lookback_sessions", "state_columns="):
            assert fragment in text, (name, fragment)


def test_star_incremental_facts_partition_by_trade_date():
    for name in STAR_INCREMENTAL_FACTS:
        text = _model(name)
        for fragment in (
            "materialized='incremental'",
            "incremental_strategy='insert_overwrite'",
            "partition_by=['months(trade_date)']",
            "full_refresh=false",
            "on_schema_change='fail'",
        ):
            assert fragment in text, (name, fragment)
        assert "'star_table'" in text, (name, "star_table")


def test_lookback_is_declared_explicitly():
    for name, spec in EXPECTED.items():
        if name in STAR_INCREMENTAL_FACTS:
            continue
        text = _model(name)
        assert _set_value(text, "lookback_rows") == str(spec["lookback_rows"]), name
        assert _set_value(text, "lookback_sessions") == str(spec["lookback_sessions"]), name


def test_state_from_this_iff_declared():
    for name, spec in EXPECTED.items():
        if name in STAR_INCREMENTAL_FACTS:
            continue
        text = _model(name)
        reads_this = "this if is_incremental() else none" in text or "{{ this }}" in text
        assert reads_this == bool(spec["state_columns"]), name
        for column in spec["state_columns"]:
            assert f"'{column}'" in text, (name, column)


def test_output_is_filtered_to_the_rewritten_months():
    for name in EXPECTED:
        part_col = PARTITION_COLUMNS.get(name, "date")
        pat = (
            r"select \* from final\s*\{%-? if is_incremental\(\) -?%\}\s*where "
            + part_col
            + r" >= \{\{ recompute_from\(\) \}\}\s*\{%-? endif -?%\}\s*$"
        )
        filter_regex = re.compile(pat)
        assert filter_regex.search(_model(name).rstrip()), name


def test_no_macro_defines_a_cte_named_final():
    for path in (ROOT / "analytics" / "dbt" / "macros").glob("*.sql"):
        assert not re.search(r"\bfinal\s+as\s*\(", path.read_text(encoding="utf-8")), path.name


D9 = {
    "__spine_daily", "__fam_price", "__fam_vwap", "__fam_group", "__fam_fundamental", "__fam_ratios", "__fam_ttm",
    "__fam_earnings", "curated_universe_membership", "curated_macro_daily", "curated_dim_date",
    "curated_fields_price_daily", "curated_fields_vwap_daily", "curated_fields_fundamental_daily",
    "curated_fields_group_daily", "curated_fields_ratios_daily", "curated_fields_rolling_daily", "__fam_benchmark",
    "__fam_rolling",
    "curated_fact_daily_price",
    "curated_fact_alpaca_daily_bar",
    "curated_fact_valuation_metric",
}


def test_d9_list_is_complete():
    assert set(EXPECTED) == D9
    incremental = {p.stem for p in CURATED.rglob("*.sql") if "materialized='incremental'" in p.read_text(encoding="utf-8")}
    assert incremental == D9


WINDOW_HINTS = ("preceding", "lag(", "lead(")


def test_window_functions_need_a_declared_lookback_or_state():
    macros = ROOT / "analytics" / "dbt" / "macros"
    for name, spec in EXPECTED.items():
        if name in STAR_INCREMENTAL_FACTS:
            continue
        text = _model(name)
        bodies = [m for m in re.findall(r"\{\{\s*(\w+_body)\(", text)]
        full = text + "".join((macros / f"{b}.sql").read_text(encoding="utf-8") for b in bodies)
        uses_window = any(h in full for h in WINDOW_HINTS)
        declared = spec["lookback_rows"] != 0 or spec["lookback_sessions"] != 0 or spec["state_columns"]
        assert declared or not uses_window, name


PERIODIC_EVENT_READERS = {"__fam_statement_periodic": "fam_statement_body", "__fam_share_count_periodic": "fam_statement_body"}


def test_split_events_are_read_from_the_whole_price_table():
    macros = ROOT / "analytics" / "dbt" / "macros"
    for model, body in PERIODIC_EVENT_READERS.items():
        text = _model(model)
        assert "materialized='table'" in text, model
        assert "price_rel=ref('__fam_price')" in text, model
        assert "recompute_from" not in (macros / f"{body}.sql").read_text(encoding="utf-8"), body
