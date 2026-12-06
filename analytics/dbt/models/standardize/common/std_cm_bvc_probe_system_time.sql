{{
    config(
        materialized='view',
        schema=var('env_standardize'),
        alias='std_cm_bvc_probe_system_time',
        tags=['layer::standardize', 'domain::common']
    )
}}

with input_data as (
    {% if model.resource_type == 'unit_test' %}
    select
        cast(k as string) as k,
        cast(v as string) as v,
        cast(biz_date as date) as biz_date,
        cast(run_date as date) as run_date,
        cast(requested_at as timestamp) as requested_at,
        cast(landing_key as bigint) as landing_key
    from {{ source('raw', 'raw_load_log') }}
    {% else %}
    select
        cast(null as string) as k,
        cast(null as string) as v,
        cast(null as date) as biz_date,
        cast(null as date) as run_date,
        cast(null as timestamp) as requested_at,
        cast(null as bigint) as landing_key
    from {{ source('raw', 'raw_load_log') }}
    where false
    {% endif %}
),

{{ bitemporal_version_chain(
    source_cte='input_data',
    key_cols=['k'],
    fingerprint_cols=['v'],
    first_known_from_expr='biz_date',
    publication={'day_offset': 0, 'time_et': '17:30'},
    first_known_from_is_system_time=true
) }}

select
    k,
    v,
    biz_date,
    source_run_date,
    source_requested_at,
    known_from,
    known_from_basis
from _bvc_versioned
