{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_listing',
        tags=['layer::curated', 'star_table']
    )
}}

select
    {{ surrogate_key(['security_id', 'valid_from']) }} as listing_key,
    security_id,
    symbol,
    exchange_code,
    valid_from,
    valid_to,
    (valid_to is null) as is_current,
    known_from,
    current_timestamp as loaded_at
from {{ ref('std_ar_listing') }}
