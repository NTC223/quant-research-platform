{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_security_identifier',
        tags=['layer::curated', 'star_table']
    )
}}

select
    {{ surrogate_key(['security_id', 'scheme', 'identifier_value', 'valid_from']) }} as security_identifier_key,
    security_id,
    scheme,
    identifier_value,
    valid_from,
    valid_to,
    valid_from_basis,
    current_timestamp as loaded_at
from {{ ref('std_pd_security_identifier') }}
