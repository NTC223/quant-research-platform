from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tests.curated.test_star_schema_inventory import _hash_batch_predicate, _query_trino_rows

PRICE_MART = "curated.curated_fields_price_daily"
VWAP_MART = "curated.curated_fields_vwap_daily"
FUNDAMENTAL_MART = "curated.curated_fields_fundamental_daily"
GROUP_MART = "curated.curated_fields_group_daily"
RATIOS_MART = "curated.curated_fields_ratios_daily"

FIELDS_DIR = Path("configs/fields")


def _one(sql: str) -> list[str | None]:
    return _query_trino_rows(sql)[0]


def test_catalog_has_215_fields():
    total = 0
    for f in sorted(FIELDS_DIR.glob("*.yaml")):
        total += len(yaml.safe_load(f.read_text(encoding="utf-8"))["fields"])
    assert total == 215, f"kỳ vọng 215 field, nhận {total}"


def test_panel_has_147_columns():
    row = _one(
        "select count(distinct column_name) from information_schema.columns "
        "where table_schema = 'curated' and table_name in ("
        "  'curated_fields_price_daily', 'curated_fields_vwap_daily', "
        "  'curated_fields_fundamental_daily', 'curated_fields_group_daily', "
        "  'curated_fields_ratios_daily'"
        ")"
    )
    assert int(row[0]) == 147


def test_derived_fields_null_when_any_input_null():
    row = _one(
        f"select count(*) from {RATIOS_MART} r "
        f"join {FUNDAMENTAL_MART} f on f.date = r.date and f.security_id = r.security_id "
        "where r.gross_margin is not null "
        "and (f.revenue is null or f.revenue = 0 or f.gross_profit is null)"
    )
    assert int(row[0]) == 0
    row = _one(
        f"select count(*) from {RATIOS_MART} r "
        f"join {FUNDAMENTAL_MART} f on f.date = r.date and f.security_id = r.security_id "
        "where r.current_ratio is not null "
        "and (f.current_liabilities is null or f.current_liabilities = 0 or f.current_assets is null)"
    )
    assert int(row[0]) == 0


def test_revenue_ttm_requires_four_periods_with_values():
    row = _one(
        "select count(*) from curated.\"__fam_ttm\" t "
        "where t.revenue_ttm is not null "
        "and (select count(distinct s.period_end_date) "
        "     from curated.\"__fam_statement_periodic\" s "
        "     where s.security_id = t.security_id "
        "       and s.period_end_date <= t.period_end_date "
        "       and s.revenue is not null) < 4"
    )
    assert int(row[0]) == 0


MARKET_CAP_ROUNDING_USD = 50_000
MARKET_CAP_MAX_ROWS_OUT_RATIO = 0.0087
MARKET_CAP_MAX_SECURITIES_OFF_RATIO = 0.0225


def test_vendor_market_cap_matches_panel():
    total_n = 0
    rows_out = 0
    securities_off = 0
    securities_compared = 0
    covered_vendor = 0
    vendor_days = 0
    panel_covered_vendor = 0
    vendor_priced = 0
    vendor_priced_days = 0
    for i in range(16):
        pred = _hash_batch_predicate("security_id", i)
        row = _one(
            "with p as ("
            "    select security_id, date, market_cap "
            "    from curated.__fam_ratios "
            f"   where market_cap is not null and not market_cap_is_vendor and {pred}"
            "), "
            "v as ("
            "    select security_id, trade_date, market_cap from ("
            "        select security_id, trade_date, market_cap, is_current, "
            "               row_number() over (partition by security_id, trade_date order by known_from, loaded_at) as rn "
            "        from curated.curated_fact_valuation_metric "
            f"       where {pred}"
            "    ) where rn = 1 or is_current"
            "), "
            "j as ("
            "    select v.security_id, v.trade_date, "
            f"          bool_or(abs(v.market_cap - p.market_cap) <= greatest(0.005 * abs(v.market_cap), {MARKET_CAP_ROUNDING_USD})) as ok_05, "
            f"          bool_or(abs(v.market_cap - p.market_cap) <= greatest(0.10 * abs(v.market_cap), {MARKET_CAP_ROUNDING_USD})) as ok_10 "
            "    from v join p on p.security_id = v.security_id and p.date = v.trade_date "
            "    group by v.security_id, v.trade_date"
            ") "
            "select count(*), "
            "count_if(not ok_05), "
            "count(distinct case when not ok_10 then security_id end), "
            "count(distinct security_id) "
            "from j"
        )
        total_n += int(row[0])
        rows_out += int(row[1])
        securities_off += int(row[2])
        securities_compared += int(row[3])
        counted = _one(
            "select count(*), count_if(rn = 1) from ("
            "    select row_number() over (partition by security_id, trade_date order by known_from) as rn "
            f"   from curated.curated_fact_valuation_metric where {pred})"
        )
        covered_vendor += int(counted[0])
        vendor_days += int(counted[1])
        priced = _one(
            "select count(*), count_if(rn = 1) from ("
            "    select row_number() over (partition by security_id, trade_date order by known_from) as rn "
            "    from curated.curated_fact_valuation_metric "
            f"   where {pred} and security_id in (select security_id from {PRICE_MART} where {pred}))"
        )
        vendor_priced += int(priced[0])
        vendor_priced_days += int(priced[1])
        panel_covered_vendor += int(_one(
            "with v as ("
            "    select security_id, trade_date "
            "    from curated.curated_fact_valuation_metric "
            f"   where {pred}"
            "), "
            "p as ("
            "    select security_id, date "
            f"   from {RATIOS_MART} "
            f"   where market_cap is not null and {pred}"
            ") "
            "select count(*) "
            "from v join p on p.security_id = v.security_id and p.date = v.trade_date"
        )[0])
    vendor_total = int(_one("select count(*) from curated.curated_fact_valuation_metric")[0])
    assert covered_vendor == vendor_total, (covered_vendor, vendor_total)
    assert total_n > 0, "không có dòng chồng lấn -- market_cap lại chết, xem Task 1"
    assert panel_covered_vendor >= 0.99 * vendor_priced, (panel_covered_vendor, vendor_priced, vendor_total)
    assert total_n >= 0.94 * vendor_priced_days, (total_n, vendor_priced_days, vendor_days)
    assert vendor_total >= 12_000_000, vendor_total
    measured = (total_n, rows_out, securities_compared, securities_off)
    assert rows_out <= MARKET_CAP_MAX_ROWS_OUT_RATIO * total_n, measured
    assert securities_off <= MARKET_CAP_MAX_SECURITIES_OFF_RATIO * securities_compared, measured


def test_market_cap_coverage_at_least_90_percent():
    lo, hi = (int(v) for v in _one(f"select min(year(date)), max(year(date)) from {PRICE_MART}"))
    eligible = covered = 0
    for y in range(lo, hi + 1):
        row = _one(
            f"select count(*), count(r.market_cap) from {PRICE_MART} p "
            f"join {FUNDAMENTAL_MART} f on f.date = p.date and f.security_id = p.security_id "
            f"left join {RATIOS_MART} r on r.date = p.date and r.security_id = p.security_id and year(r.date) = {y} "
            f"where p.raw_close is not null and f.shares_basic is not null "
            f"and year(p.date) = {y} and year(f.date) = {y}"
        )
        eligible += int(row[0])
        covered += int(row[1])
    assert eligible > 0
    assert covered / eligible >= 0.90, f"độ phủ {covered}/{eligible}"


def test_panel_has_no_duplicate_security_date():
    total_cnt = 0
    total_distinct = 0
    for i in range(16):
        pred = _hash_batch_predicate("security_id", i)
        row = _one(
            f'select count(*), count(distinct (security_id, date)) '
            f'from curated."__fam_price" where {pred}'
        )
        total_cnt += int(row[0])
        total_distinct += int(row[1])
    actual_cnt = int(_one('select count(*) from curated."__fam_price"')[0])
    assert total_cnt == actual_cnt, (
        f'curated.__fam_price: tổng số dòng cộng từ các lô ({total_cnt}) không khớp count(*) của cả bảng ({actual_cnt})'
    )
    assert total_cnt == total_distinct


def test_adv20_matches_an_independently_computed_average():
    row = _one(
        "with ranked as ("
        "  select security_id, symbol, date, raw_volume, split_basis_factor, adv20, "
        "         row_number() over (partition by security_id order by date) as rn "
        f"  from {PRICE_MART} where symbol = 'AAPL' and raw_volume is not null"
        "), "
        "recomputed as ("
        "  select a.security_id, a.date, a.adv20, "
        "         avg(b.raw_volume * a.split_basis_factor / b.split_basis_factor) as expected "
        "  from ranked a join ranked b "
        "    on b.security_id = a.security_id and b.rn between a.rn - 20 and a.rn - 1 "
        "  where a.rn >= 21 group by a.security_id, a.date, a.adv20"
        ") "
        "select count(*) from recomputed where abs(adv20 - expected) > 1e-6 * abs(expected)"
    )
    assert int(row[0]) == 0


def test_adv20_is_null_for_the_first_twenty_bars_of_each_symbol():
    row = _one(
        "with ranked as ("
        "  select security_id, adv20_asof, row_number() over (partition by security_id order by date) as rn "
        "  from curated.__fam_price where raw_volume is not null"
        ") "
        "select count(*) from ranked where rn <= 20 and adv20_asof is not null"
    )
    assert int(row[0]) == 0


def test_group_fields_cover_the_whole_panel():
    row = _one(
        f"select count(*), count(market), count(exchange), count(country) "
        f"from {GROUP_MART}"
    )
    total, market, exchange, country = (int(x) for x in row)
    assert [market, exchange] == [total, total]
    assert country > 0

    row_viol = _one(
        f"select count(*) from {GROUP_MART} p "
        "join curated.curated_dim_security s on s.security_id = p.security_id "
        "join curated.curated_dim_company c on c.cik = s.cik "
        "where p.vendor_sector is null "
        "  and c.valid_from <= p.date "
        "  and (c.valid_to is null or p.date < c.valid_to) "
        "  and c.sector is not null"
    )
    assert int(row_viol[0]) == 0

    row_viol = _one(
        f"select count(*) from {GROUP_MART} p "
        "join curated.curated_dim_security s on s.security_id = p.security_id "
        "join curated.curated_dim_company c on c.cik = s.cik "
        "where p.country is null "
        "  and c.valid_from <= p.date "
        "  and (c.valid_to is null or p.date < c.valid_to) "
        "  and c.country_code is not null"
    )
    assert int(row_viol[0]) == 0


def test_group_known_from_covers_listing_branch():
    row = _one(
        'select count(*) from curated."__fam_group" g '
        "join standardize.std_ar_listing l on l.security_id = g.security_id "
        "where l.valid_from <= g.date and (l.valid_to is null or g.date < l.valid_to) "
        "and g.known_from < l.known_from"
    )
    assert int(row[0]) == 0


def test_cap_is_market_cap_in_millions():
    row = _one(
        f"select count(*) from {RATIOS_MART} "
        f"where market_cap is not null and abs(cap * 1e6 - market_cap) > 1e-6 * abs(market_cap)"
    )
    assert int(row[0]) == 0

    row = _one(f"select count(cap), count(market_cap) from {RATIOS_MART}")
    assert int(row[0]) == int(row[1])


def test_brain_aliases_resolve_to_vendor_columns():
    doc = yaml.safe_load((FIELDS_DIR / "dimension.yaml").read_text(encoding="utf-8"))
    by_name = {f["name"]: f for f in doc["fields"]}
    assert by_name["sector"]["mart_column"] == "vendor_sector"
    assert by_name["industry"]["mart_column"] == "fama_industry"
    assert by_name["sector"]["value_type"] == "group_field"


def test_brain_gaps_are_declared_as_gaps():
    from common.catalog_curated_guard import documented_gaps

    names = set()
    for f in sorted(FIELDS_DIR.glob("*.yaml")):
        names.update(x["name"] for x in yaml.safe_load(f.read_text(encoding="utf-8"))["fields"])
    assert "vwap" in names
    assert "subindustry" not in names
    assert "subindustry" not in documented_gaps()
    assert "vwap" not in documented_gaps()


