{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_industry',
        tags=['layer::curated', 'star_table']
    )
}}

select
    industry_key,
    industry,
    current_timestamp as loaded_at
from {{ ref('std_gr_industry') }}
