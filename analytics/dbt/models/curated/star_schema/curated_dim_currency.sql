{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_currency',
        tags=['layer::curated', 'star_table']
    )
}}

select
    currency_code,
    currency_name,
    minor_unit,
    current_timestamp as loaded_at
from {{ ref('std_cm_currency') }}
