{% macro fam_ratios_body(fundamental_rel, ttm_rel, price_rel, earnings_rel, group_rel, valuation_rel=none) %}

with base as (
    select
        f.date, f.security_id,
        f.short_term_debt,
        f.long_term_debt,
        f.cash_equivalents,
        f.common_equity,
        f.shares_basic,
        f.shares_outstanding,
        f.share_factor,
        f.revenue,
        f.gross_profit,
        f.operating_income,
        f.ebitda,
        f.net_income,
        f.net_income_common,
        f.cfo,
        f.capex,
        f.free_cash_flow, f.depreciation_cf, f.stock_based_comp,
        f.rd_expense,
        f.sga_expense,
        f.income_tax,
        f.pretax_income,
        f.total_equity,
        f.total_assets,
        f.current_assets,
        f.current_liabilities,
        f.inventories,
        f.retained_earnings,
        f.total_liabilities,
        t.eps_diluted_ttm_adj,
        t.revenue_ttm,
        t.ebitda_ttm,
        t.ebit_ttm,
        t.free_cash_flow_ttm,
        t.cfo_ttm,
        t.net_income_ttm,
        t.gross_profit_ttm,
        t.avg_common_equity,
        t.avg_total_assets,
        t.avg_invested_capital,
        t.avg_capital_employed,
        t.interest_expense_ttm,
        t.cash_only,
        t.cogs_ttm, t.avg_inventories, t.avg_receivables, t.avg_accounts_payable, t.avg_pp_and_e,
        t.revenue_p0, t.revenue_p1, t.revenue_p4,
        t.gross_profit_p0, t.gross_profit_p4,
        t.net_income_p0, t.net_income_p4,
        t.eps_diluted_p0, t.eps_diluted_p4,
        t.ebitda_p0, t.ebitda_p4,
        t.free_cash_flow_p0, t.free_cash_flow_p4,
        t.total_assets_p0, t.total_assets_p4,
        t.shares_diluted_p0, t.shares_diluted_p4,
        p.raw_close as close,
        p.split_adj_factor,
        e.standardized_unexpected_earnings,
        g.vendor_sector{%- if valuation_rel is not none %},
        v.vendor_market_cap
        {%- endif %}
    from {{ fundamental_rel }} f
    left join {{ ttm_rel }}      t on t.date = f.date and t.security_id = f.security_id
    left join {{ price_rel }}    p on p.date = f.date and p.security_id = f.security_id
    left join {{ earnings_rel }} e on e.date = f.date and e.security_id = f.security_id
    left join {{ group_rel }}    g on g.date = f.date and g.security_id = f.security_id
    {%- if valuation_rel is not none %}
    left join (
        select security_id, trade_date, min_by(market_cap, known_from) as vendor_market_cap
        from {{ valuation_rel }}
        group by security_id, trade_date
    ) v on v.security_id = f.security_id and v.trade_date = f.date
    {%- endif %}
),

with_mcap as (
    select *,
           {%- if valuation_rel is not none %}
           coalesce(close * nullif(shares_outstanding, 0) * share_factor, vendor_market_cap) as market_cap,
           (close * nullif(shares_outstanding, 0) * share_factor is null and vendor_market_cap is not null) as market_cap_is_vendor,
           {%- else %}
           close * nullif(shares_outstanding, 0) * share_factor as market_cap,
           false as market_cap_is_vendor,
           {%- endif %}
           eps_diluted_ttm_adj / split_adj_factor as eps_diluted_ttm
    from base
),

derived as (
    select
        *,
        short_term_debt + long_term_debt                        as __total_debt,
        short_term_debt + long_term_debt - cash_equivalents      as __net_debt,
        market_cap + short_term_debt + long_term_debt - cash_equivalents as __ev
    from with_mcap
)

select
    date, security_id,

    market_cap,
    market_cap_is_vendor,
    market_cap / 1e6                                                 as cap,
    nullif(shares_outstanding, 0) / 1e6                              as sharesout,
    {{ safe_div('close', 'eps_diluted_ttm', mode='positive') }}      as pe_ratio,
    {{ safe_div('market_cap', 'common_equity', mode='positive') }}   as pb_ratio,
    {{ safe_div('market_cap', 'revenue_ttm') }}                      as ps_ratio,
    __total_debt                                                     as total_debt,
    __net_debt                                                       as net_debt,
    __ev                                                             as enterprise_value,
    {{ safe_div('__ev', 'ebitda_ttm', mode='positive') }}            as ev_ebitda,
    {{ safe_div('__ev', 'ebit_ttm') }}                               as ev_ebit,
    {{ safe_div('__ev', 'revenue_ttm') }}                            as ev_sales,
    {{ safe_div('__ev', 'free_cash_flow_ttm') }}                     as ev_fcf,
    {{ safe_div('market_cap', 'free_cash_flow_ttm') }}               as price_to_fcf,
    {{ safe_div('market_cap', 'cfo_ttm') }}                          as price_to_cfo,
    {{ safe_div('common_equity', 'shares_basic') }}                  as book_value_per_share,

    {{ safe_div('gross_profit', 'revenue') }}                        as gross_margin,
    {{ safe_div('operating_income', 'revenue') }}                    as operating_margin,
    {{ safe_div('ebitda', 'revenue') }}                              as ebitda_margin,
    {{ safe_div('net_income', 'revenue') }}                          as net_margin,
    {{ safe_div('net_income_common', 'revenue') }}                   as net_margin_common,
    {{ safe_div('cfo + capex', 'revenue') }}                         as fcf_margin,
    {{ safe_div('rd_expense', 'revenue') }}                          as rd_intensity,
    {{ safe_div('sga_expense', 'revenue') }}                         as sga_intensity,
    case when pretax_income > 0
         then least(greatest(income_tax / pretax_income, 0), 1)
         else 0.21 end                                               as tax_rate_effective,
    {{ safe_div('pretax_income', 'operating_income') }}              as interest_burden,

    {{ safe_div('net_income_ttm', 'avg_common_equity') }}            as roe,
    {{ safe_div('net_income_ttm', 'avg_total_assets') }}             as roa,
    ebit_ttm * (1 - case when pretax_income > 0
                         then least(greatest(income_tax / pretax_income, 0), 1)
                         else 0.21 end)                              as nopat,
    total_equity + __total_debt - cash_equivalents                   as invested_capital,
    {{ safe_div('ebit_ttm * (1 - case when pretax_income > 0 then least(greatest(income_tax / pretax_income, 0), 1) else 0.21 end)',
                'avg_invested_capital') }}                           as roic,
    {{ safe_div('ebit_ttm', 'avg_capital_employed') }}               as roce,
    {{ safe_div('gross_profit_ttm', 'avg_total_assets') }}           as gross_profit_on_assets,

    {{ safe_div('__total_debt', 'common_equity') }}                  as debt_to_equity,
    {{ safe_div('__total_debt', 'total_assets') }}                   as debt_to_assets,
    {{ safe_div('__net_debt', 'ebitda_ttm') }}                       as net_debt_to_ebitda,
    {{ safe_div('__net_debt', 'common_equity') }}                    as net_debt_to_equity,
    {{ safe_div('ebit_ttm', 'abs(interest_expense_ttm)', mode='positive') }} as interest_coverage,
    {{ safe_div('total_assets', 'common_equity') }}                  as equity_multiplier,
    case when vendor_sector = 'Financial Services' then null else
        1.2 * {{ safe_div('current_assets - current_liabilities', 'total_assets') }}
      + 1.4 * {{ safe_div('retained_earnings', 'total_assets') }}
      + 3.3 * {{ safe_div('ebit_ttm', 'total_assets') }}
      + 0.6 * {{ safe_div('market_cap', 'total_liabilities') }}
      + 1.0 * {{ safe_div('revenue_ttm', 'total_assets') }}
    end                                                              as altman_z_score,

    {{ safe_div('current_assets', 'current_liabilities') }}          as current_ratio,
    {{ safe_div('current_assets - inventories', 'current_liabilities') }} as quick_ratio,
    {{ safe_div('cash_only', 'current_liabilities') }}               as cash_ratio,
    current_assets - current_liabilities                             as working_capital,
    {{ safe_div('current_assets - current_liabilities', 'total_assets') }} as working_capital_to_assets,

    {{ safe_div('revenue_ttm', 'avg_total_assets') }}                as asset_turnover,
    {{ safe_div('cogs_ttm', 'avg_inventories') }}                    as inventory_turnover,
    {{ safe_div('revenue_ttm', 'avg_receivables') }}                 as receivables_turnover,
    {{ safe_div('cogs_ttm', 'avg_accounts_payable') }}               as payables_turnover,
    {{ safe_div('365', 'cogs_ttm / nullif(avg_inventories, 0)') }}   as days_inventory_outstanding,
    {{ safe_div('365', 'revenue_ttm / nullif(avg_receivables, 0)') }} as days_sales_outstanding,
    {{ safe_div('365', 'cogs_ttm / nullif(avg_accounts_payable, 0)') }} as days_payable_outstanding,
    {{ safe_div('365', 'revenue_ttm / nullif(avg_receivables, 0)') }}
      + {{ safe_div('365', 'cogs_ttm / nullif(avg_inventories, 0)') }}
      - {{ safe_div('365', 'cogs_ttm / nullif(avg_accounts_payable, 0)') }} as cash_conversion_cycle,
    {{ safe_div('revenue_ttm', 'avg_pp_and_e') }}                    as fixed_asset_turnover,

    {{ safe_div('revenue_p0', 'revenue_p4') }} - 1                   as revenue_growth_yoy,
    {{ safe_div('revenue_p0', 'revenue_p1') }} - 1                   as revenue_growth_qoq,
    {{ safe_div('gross_profit_p0', 'gross_profit_p4') }} - 1         as gross_profit_growth_yoy,
    {{ safe_div('net_income_p0', 'net_income_p4') }} - 1             as net_income_growth_yoy,
    {{ safe_div('eps_diluted_p0', 'eps_diluted_p4') }} - 1           as eps_growth_yoy,
    {{ safe_div('ebitda_p0', 'ebitda_p4') }} - 1                     as ebitda_growth_yoy,
    {{ safe_div('free_cash_flow_p0', 'free_cash_flow_p4') }} - 1     as fcf_growth_yoy,
    {{ safe_div('total_assets_p0', 'total_assets_p4') }} - 1         as total_assets_growth_yoy,
    {{ safe_div('shares_diluted_p0', 'shares_diluted_p4') }} - 1     as shares_growth_yoy,

    {{ safe_div('cfo', 'net_income', mode='sign_aware') }}           as cfo_to_net_income,
    {{ safe_div('net_income_ttm - cfo_ttm', 'avg_total_assets') }}   as accruals_ratio,
    {{ safe_div('free_cash_flow', 'net_income', mode='sign_aware') }} as fcf_to_earnings,
    {{ safe_div('-capex', 'revenue') }}                          as capex_to_revenue,
    {{ safe_div('-capex', 'depreciation_cf', mode='sign_aware') }} as capex_to_depreciation,
    {{ safe_div('stock_based_comp', 'revenue') }}                    as stock_comp_to_revenue,

    standardized_unexpected_earnings

from derived

{% endmacro %}
