{% macro fam_fundamental_body(statement_rel, share_count_rel, spine_rel, price_rel) %}

with stmt as (
    {{ collapse_asof(
        source_rel=statement_rel,
        key_cols=['security_id'],
        spine_rel=spine_rel,
        shape='A',
        max_staleness_days=180,
        period_col='period_end_date'
    ) }}
),

shares as (
    {{ collapse_asof(
        source_rel=share_count_rel,
        key_cols=['security_id'],
        spine_rel=spine_rel,
        shape='A',
        max_staleness_days=180,
        period_col='observation_date'
    ) }}
),

basis as (
    select date, security_id, split_adj_factor
    from {{ price_rel }}
)

select
    s.date,
    s.security_id,
    i.period_end_date                                               as statement_period_end_date,

    i.revenue,
    i.cost_of_revenue                                               as cogs,
    i.gross_profit,
    i.research_and_development_expenses                             as rd_expense,
    i.selling_general_and_administrative_expenses                   as sga_expense,
    i.operating_income,
    i.interest_expense,
    i.income_before_tax                                             as pretax_income,
    i.income_tax_expense                                            as income_tax,
    i.net_income_consolidated                                       as net_income,
    i.net_income_common,
    i.ebitda,
    i.depreciation_and_amortization                                 as depreciation,
    i.eps_basic_adj / p.split_adj_factor                            as eps_basic,
    i.eps_diluted_adj / p.split_adj_factor                          as eps_diluted,
    i.shares_basic_adj * p.split_adj_factor                         as shares_basic,
    i.shares_diluted_adj * p.split_adj_factor                       as shares_diluted,

    i.total_assets,
    i.current_assets,
    i.cash_and_equivalents + coalesce(i.investments_current, 0)     as cash_equivalents,
    i.receivables,
    i.inventory                                                     as inventories,
    i.non_current_assets,
    i.property_plant_equipment_net                                  as pp_and_e,
    i.goodwill_and_intangibles                                      as intangibles,
    i.total_liabilities,
    i.current_liabilities,
    i.payables                                                      as accounts_payable,
    i.debt_current                                                  as short_term_debt,
    i.debt_non_current                                              as long_term_debt,
    i.equity_parent                                                 as total_equity,
    i.equity_parent                                                 as common_equity,
    i.retained_earnings,
    sh.shares_outstanding_adj * p.split_adj_factor                  as shares_outstanding,

    i.operating_cash_flow                                           as cfo,
    i.investing_cash_flow                                           as cfi,
    i.financing_cash_flow                                           as cff,
    i.capital_expenditure                                           as capex,
    i.depreciation_and_amortization                                 as depreciation_cf,
    i.stock_based_compensation                                      as stock_based_comp,
    i.dividends_paid,
    i.net_change_in_cash                                            as net_change_cash,
    i.operating_cash_flow + i.capital_expenditure                   as free_cash_flow,

    i.operating_expenses                                            as operating_expense,
    i.ebit,
    i.non_current_liabilities,
    i.net_income - coalesce(i.net_income_from_discontinued_operations, 0) as income_before_extraordinary,
    i.cash_and_equivalents                                          as cash,
    {{ safe_div('i.revenue', 'i.shares_basic_adj * p.split_adj_factor') }} as sales_per_share,

    greatest(i.known_from, sh.known_from)                           as known_from,
    current_timestamp                                               as loaded_at,
    sh.share_factor                                                 as share_factor

from {{ spine_rel }} s
left join stmt   i  on i.date = s.date and i.security_id = s.security_id
left join shares sh on sh.date = s.date and sh.security_id = s.security_id
left join basis  p  on p.date = s.date and p.security_id = s.security_id

{% endmacro %}
