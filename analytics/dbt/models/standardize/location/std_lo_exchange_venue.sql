{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_lo_exchange_venue',
        tags=['layer::standardize', 'domain::location']
    )
}}

with current_tickers as (
    {{ sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table']) }}
      and _sl.source_table = 'SEP'
),

codes as (
    select exchange as exchange_code
    from current_tickers
    union
    select nullif(nullif(trim(contraname), ''), 'N/A') as exchange_code
    from {{ source('raw', 'raw_sharadar_actions') }}
    where action in ('exchangefrom', 'exchangeto')
)

select distinct exchange_code
from codes
where exchange_code is not null
