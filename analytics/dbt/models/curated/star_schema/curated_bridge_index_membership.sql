{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_bridge_index_membership',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_ar_index_membership') }}
)

select
    index_symbol,
    security_id,
    valid_from,
    valid_to,
    (valid_to is null) as is_active_member,
    announced_date,
    known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['index_symbol', 'security_id', 'valid_from']) }}
from src
