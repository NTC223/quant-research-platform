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
        alias='__fam_vwap',
        tags=['layer::curated', 'internal'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=[]
    )
}}

with alpaca_bars as (
    select
        security_id,
        trade_date,
        raw_vwap,
        raw_close,
        trade_count,
        row_number() over (
            partition by security_id, trade_date
            order by known_from desc, source_run_date desc
        ) as rn
    from {{ ref('std_tx_alpaca_daily_bar') }}
),

alpaca_latest as (
    select
        security_id,
        trade_date,
        raw_vwap,
        raw_close,
        trade_count
    from alpaca_bars
    where rn = 1
),

vwap_calc as (
    select
        p.security_id,
        p.date,
        coalesce(p.raw_close * (v.raw_vwap / v.raw_close), (p.raw_high + p.raw_low + p.raw_close) / 3) as raw_vwap,
        v.trade_count as num_trades
    from {{ ref('__fam_price') }} p
    left join alpaca_latest v
        on v.security_id = p.security_id and v.trade_date = p.date
),

final as (
    select
        security_id,
        date,
        raw_vwap,
        num_trades
    from vwap_calc
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
