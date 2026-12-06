{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_tx_insider_transaction_type',
        tags=['layer::standardize', 'domain::transaction']
    )
}}

select
    transaction_code,
    description,
    category
from {{ ref('seed_sec_transaction_code') }}
