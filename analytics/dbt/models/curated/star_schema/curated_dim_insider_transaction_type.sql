{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_insider_transaction_type',
        tags=['layer::curated', 'star_table']
    )
}}

select
    transaction_code,
    description,
    category,
    current_timestamp as loaded_at
from {{ ref('std_tx_insider_transaction_type') }}
