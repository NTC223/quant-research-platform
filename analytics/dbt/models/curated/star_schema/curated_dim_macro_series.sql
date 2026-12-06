{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_macro_series',
        tags=['layer::curated', 'star_table']
    )
}}

select
    series_id,
    field_name,
    frequency,
    unit,
    tenor,
    is_revisable,
    publication_lag_days,
    first_vintage_date,
    current_timestamp as loaded_at
from {{ ref('std_cm_macro_series') }}
