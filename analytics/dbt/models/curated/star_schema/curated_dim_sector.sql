{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_sector',
        tags=['layer::curated', 'star_table']
    )
}}

select
    sector_key,
    sector,
    current_timestamp as loaded_at
from {{ ref('std_gr_sector') }}
