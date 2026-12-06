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
        alias='curated_fields_vwap_daily',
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
    v.raw_vwap,
    current_timestamp as loaded_at,
    cast(v.num_trades as bigint) as num_trades
from {{ ref('__spine_daily') }} s
left join {{ ref('__fam_vwap') }}        v on v.date = s.date and v.security_id = s.security_id
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
