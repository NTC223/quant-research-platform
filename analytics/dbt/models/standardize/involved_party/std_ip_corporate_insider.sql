{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ip_corporate_insider',
        tags=['layer::standardize', 'domain::involved_party']
    )
}}

with raw_insiders as (
    select
        concat('I', upper(substring(sha2(upper(trim(ownername)), 256), 1, 15))) as insider_key,
        trim(ownername) as owner_name
    from {{ source('raw', 'raw_sharadar_insiders') }}
    where ownername is not null and trim(ownername) <> ''
)

select
    insider_key,
    min(owner_name) as owner_name
from raw_insiders
group by insider_key
