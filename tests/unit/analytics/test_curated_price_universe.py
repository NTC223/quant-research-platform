import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
PRICE = (DBT / "macros" / "fam_price_body.sql").read_text(encoding="utf-8")
UNIVERSE = (DBT / "macros" / "universe_membership_body.sql").read_text(encoding="utf-8")
SPINE = (DBT / "models" / "curated" / "_internal" / "__spine_daily.sql").read_text(encoding="utf-8")
PRICE_MODEL = (DBT / "models" / "curated" / "_internal" / "__fam_price.sql").read_text(encoding="utf-8")
UNIVERSE_MODEL = (DBT / "models" / "curated" / "curated_universe_membership.sql").read_text(encoding="utf-8")
SCHEMA = yaml.safe_load((DBT / "models" / "curated" / "schema.yml").read_text(encoding="utf-8"))


def _sql(text: str) -> str:
    text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    return "\n".join(line.split("--")[0] for line in text.splitlines())


def _keys(model: str) -> list[list[str]]:
    block = next(m for m in SCHEMA["models"] if m["name"] == model)
    return [t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
            for t in block.get("data_tests", []) if isinstance(t, dict)]


def test_price_family_never_uses_symbol() -> None:
    assert not re.search(r"\bsymbol\b", _sql(PRICE))
    assert "partition by security_id" in PRICE


def test_price_family_takes_spinoffs() -> None:
    assert "{% macro fam_price_body(bars_rel, split_rel, dividend_rel, spinoff_rel, next_trading_day_rel, recompute_from=none, lookback_rows=0, state_rel=none) %}" in PRICE
    assert "spinoff_rel=ref('std_ev_spinoff')" in PRICE_MODEL


def test_spinoff_is_converted_from_vendor_basis_to_raw_basis() -> None:
    assert "coalesce(sp.spinoff_value_vendor_basis, 0) / c.split_adj_factor" in PRICE


def test_dividend_field_excludes_spinoff() -> None:
    assert re.search(r"f\.cash_dividend\s+as dividend", PRICE)
    assert "raw_close / nullif(raw_close + total_distribution, 0)" in PRICE
    assert "prev_close_on_today_basis" not in PRICE


def test_bad_distribution_does_not_erase_a_same_day_split() -> None:
    assert "ln(split_f) + coalesce(ln(case when div_f > 0 then div_f end), 0.0)" in PRICE
    assert "ln(split_f * div_f)" not in _sql(PRICE)


def test_price_family_exposes_the_split_basis() -> None:
    final = PRICE[PRICE.rindex("\nselect"):]
    assert "split_adj_factor," in final
    assert "total_distribution," in final


def test_universe_is_keyed_by_security_and_limited_to_candidates() -> None:
    assert not re.search(r"\bp\.symbol\b", _sql(UNIVERSE))
    assert re.search(r"c\.security_id\s*=\s*p\.security_id", UNIVERSE)
    assert "is_universe_candidate" not in UNIVERSE
    assert "partition by security_id order by trading_day_no" in UNIVERSE
    assert "security_rel=ref('std_pd_security')" in UNIVERSE_MODEL
    assert "candidate_rel=ref('__universe_candidate_interval')" in UNIVERSE_MODEL


def test_spine_carries_only_the_key() -> None:
    assert "select date, security_id" in SPINE
    assert not re.search(r"\bsymbol\b", _sql(SPINE))


def test_schema_keys() -> None:
    assert _keys("curated_universe_membership") == [["date", "security_id"]]
    assert _keys("__fam_price") == [["date", "security_id"]]
