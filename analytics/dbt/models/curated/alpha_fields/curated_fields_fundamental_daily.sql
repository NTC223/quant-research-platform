{% set lookback_rows = 0 %}
{% set lookback_sessions = 0 %}
{{
    config(
        materialized='incremental',
        full_refresh=false,
        incremental_strategy='insert_overwrite',
        partition_by=['months(date)'],
        on_schema_change='fail',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fields_fundamental_daily',
        tags=['layer::curated', 'engine_table'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=[]
    )
}}

with final as (
select
    s.date,
    s.security_id,
    f.revenue,
    f.cogs,
    f.gross_profit,
    f.rd_expense,
    f.sga_expense,
    f.operating_income,
    f.interest_expense,
    f.pretax_income,
    f.income_tax,
    f.net_income,
    f.net_income_common,
    f.ebitda,
    f.depreciation,
    f.eps_basic,
    f.eps_diluted,
    f.shares_basic,
    f.shares_diluted,
    f.total_assets,
    f.current_assets,
    f.cash_equivalents,
    f.receivables,
    f.inventories,
    f.non_current_assets,
    f.pp_and_e,
    f.intangibles,
    f.total_liabilities,
    f.current_liabilities,
    f.accounts_payable,
    f.short_term_debt,
    f.long_term_debt,
    f.total_equity,
    f.common_equity,
    f.retained_earnings,
    f.shares_outstanding,
    f.cfo,
    f.cfi,
    f.cff,
    f.capex,
    f.depreciation_cf,
    f.stock_based_comp,
    f.dividends_paid,
    f.net_change_cash,
    f.free_cash_flow,
    f.operating_expense,
    f.ebit,
    f.non_current_liabilities,
    f.income_before_extraordinary,
    f.cash,
    f.sales_per_share,
    current_timestamp as loaded_at
from {{ ref('__spine_daily') }} s
left join {{ ref('__fam_fundamental') }} f on f.date = s.date and f.security_id = s.security_id
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
