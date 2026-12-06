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
        alias='curated_fields_group_daily',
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
    g.vendor_sector,
    g.vendor_industry,
    g.market,
    g.exchange,
    g.country,
    current_timestamp as loaded_at,
    g.fama_industry
from {{ ref('__spine_daily') }} s
left join {{ ref('__fam_group') }}       g on g.date = s.date and g.security_id = s.security_id
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
