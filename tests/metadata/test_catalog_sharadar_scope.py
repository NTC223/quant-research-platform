import csv
import re
from pathlib import Path

import yaml

from alpha_dsl.fields import Grain
from alpha_dsl.yaml_catalog import load_catalog_dir
from packages.common.catalog_curated_guard import BASIS_COLUMNS, KEYS, check

ROOT = Path(__file__).resolve().parents[2]
FIELDS_DIR = ROOT / "configs" / "fields"
SOURCES = yaml.safe_load((ROOT / "configs" / "curated" / "field_sources.yaml").read_text(encoding="utf-8"))["fields"]
DBT = ROOT / "analytics" / "dbt"
FAMILY_MARTS = [
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
    "curated_fields_rolling_daily",
]
SEED = DBT / "seeds" / "seed_macro_series.csv"

REMOVED = {
    "eps_estimate_cur_q", "eps_estimate_next_q", "eps_estimate_cur_y", "eps_estimate_next_y",
    "revenue_estimate_cur_q", "revenue_estimate_next_q", "num_analysts_eps", "num_analysts_rating",
    "rating_strong_buy", "rating_buy", "rating_hold", "rating_sell", "rating_strong_sell",
    "price_target_mean", "price_target_high", "price_target_low",
    "analyst_upgrade_count", "analyst_downgrade_count", "analyst_action_count",
    "security_rating", "rating_score_overall", "rating_score_dcf", "rating_score_roe", "rating_score_roa",
    "rating_score_de", "rating_score_pe", "rating_score_pb",
    "short_interest", "short_interest_prev", "avg_daily_volume",
    "price_target_upside", "eps_revision_1m", "eps_revision_3m", "pe_ratio_fwd", "earnings_surprise_pct",
    "earnings_surprise_sign", "revenue_surprise_pct", "analyst_consensus_score", "short_ratio",
    "short_float_pct", "short_interest_change", "revenue_segment_hhi", "top_segment_revenue_share",
    "owner_earnings", "revenue_per_employee",
    "maintenance_capex", "float_shares", "employee_count",
}
GAPS: set[str] = set()


def _catalog():
    return load_catalog_dir(FIELDS_DIR)


def _standardize_columns() -> dict[str, set[str]]:
    erd = (ROOT / "docs" / "erd" / "standardize-layer.dbml").read_text(encoding="utf-8")
    columns: dict[str, set[str]] = {}
    for model, body in re.findall(r"^Table [a-z_]+\.([a-z_0-9]+) \{\n(.*?)^\}", erd, flags=re.S | re.M):
        columns[model] = set(re.findall(r"^  ([a-z_0-9]+) ", body, flags=re.M))
    if "std_tx_daily_price_bar" in columns:
        columns["std_tx_daily_price_bar"] -= {"open", "high", "low", "close", "volume"}
        columns["std_tx_daily_price_bar"] |= {"raw_open", "raw_high", "raw_low", "raw_close", "raw_volume"}
    return columns


def _mart_columns(mart_name: str) -> set[str]:
    sql = (DBT / "models" / "curated" / "alpha_fields" / f"{mart_name}.sql").read_text(encoding="utf-8")
    sql = "\n".join(line.split("--")[0] for line in re.sub(r"\{#.*?#\}", "", sql, flags=re.S).splitlines())
    found = re.findall(r"^\s+[pfgrv]\.([a-z_0-9]+)(?:\s+as\s+([a-z_0-9]+))?,?\s*$", sql, flags=re.M)
    wrapped = re.findall(r"^\s+(?:coalesce|cast)\(\s*[pfgrv]\..*\)\s+as\s+([a-z_0-9]+),?\s*$", sql, flags=re.M)
    return {alias or column for column, alias in found} | set(wrapped)


def _macro_columns() -> set[str]:
    with SEED.open(encoding="utf-8", newline="") as handle:
        return {row["field_name"] for row in csv.DictReader(handle)}


def test_the_three_files_without_a_source_are_gone() -> None:
    assert sorted(p.name for p in FIELDS_DIR.glob("*.yaml")) == [
        "derived_ohlcv.yaml", "dimension.yaml", "fundamentals.yaml", "macro.yaml", "price.yaml", "ratios.yaml", "rolling.yaml",
    ]


def test_removed_fields_are_gone_everywhere() -> None:
    assert len(REMOVED) == 48
    assert set(_catalog().specs()) & REMOVED == set()
    assert {e["field"] for e in SOURCES} & REMOVED == set()


def test_catalog_and_field_sources_list_the_same_209_fields() -> None:
    catalog = set(_catalog().specs())
    sources = [e["field"] for e in SOURCES]
    assert len(sources) == len(set(sources)) == 209
    assert catalog == set(sources)


def test_gap_list_is_exactly_the_documented_gap() -> None:
    assert {e["field"] for e in SOURCES if e.get("kind") == "gap"} == GAPS
    assert len(GAPS) == 0
    for entry in SOURCES:
        if entry.get("kind") == "gap":
            assert "Polygon" not in entry.get("reason", ""), entry["field"]


def test_no_entry_mentions_a_removed_source() -> None:
    for entry in SOURCES:
        text = " ".join(str(v) for v in entry.values())
        for word in ("std_bd_", "std_ip_workforce", "std_ac_owner_earnings", "share_class_figi"):
            assert word not in text, f"{entry['field']}: {word}"
    for path in FIELDS_DIR.glob("*.yaml"):
        text = path.read_text(encoding="utf-8")
        assert "SimFin" not in text and "share_class_figi" not in text, path.name


def test_guard_is_green_against_the_columns_the_models_expose() -> None:
    for mart in FAMILY_MARTS:
        assert KEYS[mart] == {"date", "security_id", "loaded_at"}
    curated = {mart: _mart_columns(mart) | KEYS[mart] for mart in FAMILY_MARTS}
    curated["curated_macro_daily"] = _macro_columns() | KEYS["curated_macro_daily"]
    assert check(_catalog(), curated) == []


def test_basis_columns_are_exempt_but_unknown_columns_are_still_orphans() -> None:
    mart = "curated_fields_price_daily"
    base = {m: _mart_columns(m) | KEYS[m] for m in FAMILY_MARTS}
    base["curated_macro_daily"] = _macro_columns() | KEYS["curated_macro_daily"]
    assert BASIS_COLUMNS[mart] == {"price_basis_factor", "split_basis_factor"}
    assert BASIS_COLUMNS[mart] <= base[mart]
    assert check(_catalog(), base) == []
    base[mart] = base[mart] | {"not_a_field"}
    assert check(_catalog(), base) == [f"curated column '{mart}.not_a_field' has no catalog field"]


def test_every_live_macro_field_has_a_seed_row() -> None:
    macro = {s.name for s in _catalog().specs().values() if s.grain == Grain.MACRO_DAILY}
    assert macro - GAPS == _macro_columns()


def test_fields_whose_meaning_changed_say_so() -> None:
    specs = _catalog().specs()
    assert "shares_outstanding" in specs["market_cap"].description
    assert "equity_parent" in specs["total_equity"].description or "công ty mẹ" in specs["total_equity"].description
    assert "goodwill" in specs["intangibles"].description.lower()
    assert specs["standardized_unexpected_earnings"].pit_semantics == "filing"
