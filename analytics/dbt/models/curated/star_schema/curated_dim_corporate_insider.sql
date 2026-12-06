{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_corporate_insider',
        tags=['layer::curated', 'star_table']
    )
}}

select
    insider_key,
    owner_name,
    current_timestamp as loaded_at
from {{ ref('std_ip_corporate_insider') }}
