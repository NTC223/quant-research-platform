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
        alias='curated_fields_price_daily',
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
    p.raw_open,
    p.raw_high,
    p.raw_low,
    p.raw_close,
    p.raw_volume,
    p.typical_price_asof as typical_price,
    p.returns,
    p.log_return,
    p.dollar_volume,
    p.amplitude,
    p.gap_pct,
    p.prev_close_asof as prev_close,
    p.adv20_asof as adv20,
    coalesce(p.split, 1) as split,
    coalesce(p.dividend, 0) as dividend,
    current_timestamp as loaded_at,
    p.price_basis_factor,
    p.split_basis_factor
from {{ ref('__spine_daily') }} s
left join {{ ref('__fam_price') }}       p on p.date = s.date and p.security_id = s.security_id
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
