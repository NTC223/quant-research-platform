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
        alias='__fam_ttm',
        tags=['layer::curated', 'internal'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=[]
    )
}}

with final as (
{{ collapse_asof(
    source_rel=ref('__fam_ttm_periodic'),
    key_cols=['security_id'],
    spine_rel=ref('__spine_daily'),
    shape='A',
    max_staleness_days=180,
    period_col='period_end_date',
    exclude_cols=['period_end_date', '__n_flow', '__n_all']
) }}
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
