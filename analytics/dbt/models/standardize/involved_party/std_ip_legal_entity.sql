{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ip_legal_entity',
        tags=['layer::standardize', 'domain::involved_party']
    )
}}

select distinct
    cik
from {{ ref('std_ip_legal_entity_version') }}
where cik is not null
