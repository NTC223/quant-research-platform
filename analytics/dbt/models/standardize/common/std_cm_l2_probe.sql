{{
    config(
        materialized='view',
        schema=var('env_standardize'),
        alias='std_cm_l2_probe',
        tags=['layer::standardize', 'domain::common']
    )
}}

with input_data as (
    {% if model.resource_type == 'unit_test' %}
    select
        cast(published_at as timestamp) as published_at
    from {{ source('raw', 'raw_load_log') }}
    {% else %}
    select
        cast(null as timestamp) as published_at
    from {{ source('raw', 'raw_load_log') }}
    where false
    {% endif %}
),

joined as (
    select
        p.published_at,
        {{ l2_known_from('cal', et_date('p.published_at'), et_after_cutoff('p.published_at')) }} as known_from
    from input_data p
    left join {{ prev_session() }} cal
      on cal.calendar_date = {{ et_date('p.published_at') }}
)

select
    published_at,
    known_from
from joined
