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
        alias='__fam_group',
        tags=['layer::curated', 'internal'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=[]
    )
}}

with final as (
{{ fam_group_body(
    listing_rel=ref('std_ar_listing'),
    spine_rel=ref('__spine_daily'),
    security_rel=ref('std_pd_security'),
    legal_entity_rel=ref('std_ip_legal_entity_version')
) }}
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
