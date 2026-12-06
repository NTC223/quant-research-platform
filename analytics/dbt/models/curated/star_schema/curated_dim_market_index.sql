{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_market_index',
        tags=['layer::curated', 'star_table']
    )
}}

select
    index_symbol,
    entity_name_key,
    entity_name,
    current_timestamp as loaded_at
from {{ ref('std_pd_market_index') }}
