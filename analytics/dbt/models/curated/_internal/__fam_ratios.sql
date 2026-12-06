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
        alias='__fam_ratios',
        tags=['layer::curated', 'internal'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=[]
    )
}}

with final as (
{{ fam_ratios_body(
    fundamental_rel=ref('__fam_fundamental'),
    ttm_rel=ref('__fam_ttm'),
    price_rel=ref('__fam_price'),
    earnings_rel=ref('__fam_earnings'),
    group_rel=ref('__fam_group'),
    valuation_rel=ref('std_ac_valuation_metric')
) }}
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
