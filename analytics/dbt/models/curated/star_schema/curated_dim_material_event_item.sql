{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_material_event_item',
        tags=['layer::curated', 'star_table']
    )
}}

select
    event_code,
    item_number,
    item_name,
    current_timestamp as loaded_at
from {{ ref('seed_sec_8k_item') }}
