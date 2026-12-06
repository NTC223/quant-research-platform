{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_cm_macro_series',
        tags=['layer::standardize', 'domain::common']
    )
}}

select
    series_id,
    field_name,
    frequency,
    unit,
    tenor,
    revisable as is_revisable,
    publication_lag_days,
    first_vintage_date,
    publication_calendar,
    publication_day_offset,
    publication_time_et
from {{ ref('seed_macro_series') }}
