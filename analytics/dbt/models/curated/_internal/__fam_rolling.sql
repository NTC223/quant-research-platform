{% set lookback_rows = 253 %}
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
        alias='__fam_rolling',
        tags=['layer::curated', 'internal'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=[]
    )
}}

with final as (
{{ fam_rolling_body(
    price_rel=ref('__fam_price'),
    benchmark_rel=ref('__fam_benchmark'),
    trading_day_rel=trading_days(),
    recompute_from=recompute_from(),
    lookback_rows=lookback_rows
) }}
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
