{% macro _ttm_flow(expr) -%}
case when count(distinct case when __rank <= 3 and ({{ expr }}) is not null then period_end_date end) = 4
     then sum(case when __rank <= 3 then {{ expr }} end) end
{%- endmacro %}

{% macro fam_ttm_body(statement_rel) %}

{%- set flow_complete = "count(distinct case when __rank <= 3 then period_end_date end) = 4" -%}
{%- set stock_complete = "count(distinct period_end_date) = 5" -%}

with periods as (
    select
        security_id, period_end_date, period, known_from,
        revenue, cost_of_revenue, gross_profit, operating_income, interest_expense,
        income_before_tax, income_tax_expense, ebitda,
        net_income_consolidated as net_income, net_income_common,
        eps_diluted_adj, shares_diluted_adj,
        total_assets, current_liabilities, equity_parent,
        cash_and_equivalents, coalesce(investments_current, 0) as investments_current,
        inventory, receivables, payables, property_plant_equipment_net,
        debt_current, debt_non_current,
        operating_cash_flow as cfo, capital_expenditure
    from {{ statement_rel }}
),

windowed as (
    {{ period_window_body(
        source_rel='periods',
        key_col='security_id',
        axis_col='period_end_date',
        n=5
    ) }}
)

select
    security_id,
    __target_axis                                       as period_end_date,
    __as_of                                             as known_from,

    {{ _ttm_flow('revenue') }}                                as revenue_ttm,
    {{ _ttm_flow('cost_of_revenue') }}                        as cogs_ttm,
    {{ _ttm_flow('gross_profit') }}                           as gross_profit_ttm,
    {{ _ttm_flow('net_income') }}                             as net_income_ttm,
    {{ _ttm_flow('net_income_common') }}                      as net_income_common_ttm,
    {{ _ttm_flow('interest_expense') }}                       as interest_expense_ttm,
    {{ _ttm_flow('cfo') }}                                    as cfo_ttm,
    {{ _ttm_flow('cfo + capital_expenditure') }}              as free_cash_flow_ttm,
    {{ _ttm_flow('ebitda') }}                                 as ebitda_ttm,
    {{ _ttm_flow('income_before_tax + interest_expense') }}   as ebit_ttm,
    {{ _ttm_flow('operating_income') }}                       as operating_income_ttm,

    {{ _ttm_flow('eps_diluted_adj') }}                        as eps_diluted_ttm_adj,

    case when {{ stock_complete }}
         then (max(case when __rank = 0 then total_assets end)
             + max(case when __rank = 4 then total_assets end)) / 2 end as avg_total_assets,
    case when {{ stock_complete }}
         then (max(case when __rank = 0 then equity_parent end)
             + max(case when __rank = 4 then equity_parent end)) / 2 end as avg_common_equity,
    case when {{ stock_complete }}
         then (max(case when __rank = 0 then equity_parent + debt_current + debt_non_current - (cash_and_equivalents + investments_current) end)
             + max(case when __rank = 4 then equity_parent + debt_current + debt_non_current - (cash_and_equivalents + investments_current) end)) / 2 end as avg_invested_capital,
    case when {{ stock_complete }}
         then (max(case when __rank = 0 then inventory end)
             + max(case when __rank = 4 then inventory end)) / 2 end as avg_inventories,
    case when {{ stock_complete }}
         then (max(case when __rank = 0 then receivables end)
             + max(case when __rank = 4 then receivables end)) / 2 end as avg_receivables,
    case when {{ stock_complete }}
         then (max(case when __rank = 0 then payables end)
             + max(case when __rank = 4 then payables end)) / 2 end as avg_accounts_payable,
    case when {{ stock_complete }}
         then (max(case when __rank = 0 then property_plant_equipment_net end)
             + max(case when __rank = 4 then property_plant_equipment_net end)) / 2 end as avg_pp_and_e,
    case when {{ stock_complete }}
         then (max(case when __rank = 0 then total_assets - current_liabilities end)
             + max(case when __rank = 4 then total_assets - current_liabilities end)) / 2 end as avg_capital_employed,

    max(case when __rank = 0 then cash_and_equivalents end)         as cash_only,

    max(case when __rank = 0 then revenue end)                      as revenue_p0,
    max(case when __rank = 1 then revenue end)                      as revenue_p1,
    max(case when __rank = 4 then revenue end)                      as revenue_p4,
    max(case when __rank = 0 then gross_profit end)                 as gross_profit_p0,
    max(case when __rank = 4 then gross_profit end)                 as gross_profit_p4,
    max(case when __rank = 0 then net_income end)                   as net_income_p0,
    max(case when __rank = 4 then net_income end)                   as net_income_p4,
    max(case when __rank = 0 then eps_diluted_adj end)              as eps_diluted_p0,
    max(case when __rank = 4 then eps_diluted_adj end)              as eps_diluted_p4,
    max(case when __rank = 0 then ebitda end)                       as ebitda_p0,
    max(case when __rank = 4 then ebitda end)                       as ebitda_p4,
    max(case when __rank = 0 then cfo + capital_expenditure end)    as free_cash_flow_p0,
    max(case when __rank = 4 then cfo + capital_expenditure end)    as free_cash_flow_p4,
    max(case when __rank = 0 then total_assets end)                 as total_assets_p0,
    max(case when __rank = 4 then total_assets end)                 as total_assets_p4,
    max(case when __rank = 0 then shares_diluted_adj end)           as shares_diluted_p0,
    max(case when __rank = 4 then shares_diluted_adj end)           as shares_diluted_p4

from windowed
group by security_id, __target_axis, __as_of

{% endmacro %}
