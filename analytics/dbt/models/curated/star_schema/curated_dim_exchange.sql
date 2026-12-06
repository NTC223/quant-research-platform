{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_exchange',
        tags=['layer::curated', 'star_table']
    )
}}

select
    exchange_code,
    current_timestamp as loaded_at
from {{ ref('std_lo_exchange_venue') }}
