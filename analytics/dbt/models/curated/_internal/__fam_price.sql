{% set lookback_rows = 20 %}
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
        alias='__fam_price',
        tags=['layer::curated', 'internal'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=['price_basis_factor', 'split_basis_factor']
    )
}}

with final as (
{{ fam_price_body(
    bars_rel=ref('std_tx_daily_price_bar'),
    split_rel=ref('std_ev_stock_split'),
    dividend_rel=ref('std_ev_cash_dividend'),
    spinoff_rel=ref('std_ev_spinoff'),
    next_trading_day_rel=next_trading_day(),
    recompute_from=recompute_from(),
    lookback_rows=lookback_rows,
    state_rel=this if is_incremental() else none
) }}
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
