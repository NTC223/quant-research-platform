{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_country',
        tags=['layer::curated', 'star_table']
    )
}}

select
    country_code,
    country_name,
    region,
    current_timestamp as loaded_at
from {{ ref('std_lo_country') }}
