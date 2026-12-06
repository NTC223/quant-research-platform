{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_gr_sector',
        tags=['layer::standardize', 'domain::group']
    )
}}

with current_tickers as (
    {{ sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table']) }}
      and _sl.source_table = 'SEP'
),

normalized as (
    select
        upper(trim(sector)) as sector_key,
        sector as sector
    from current_tickers
    where nullif(trim(sector), '') is not null
),

ranked as (
    select
        *,
        row_number() over (
            partition by sector_key
            order by sector
        ) as rn
    from normalized
)

select distinct
    sector_key,
    sector
from ranked
where rn = 1
