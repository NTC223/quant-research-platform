{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_gr_industry',
        tags=['layer::standardize', 'domain::group']
    )
}}

with current_tickers as (
    {{ sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table']) }}
      and _sl.source_table = 'SEP'
),

normalized as (
    select
        upper(trim(industry)) as industry_key,
        industry as industry
    from current_tickers
    where nullif(trim(industry), '') is not null
),

ranked as (
    select
        *,
        row_number() over (
            partition by industry_key
            order by industry
        ) as rn
    from normalized
)

select distinct
    industry_key,
    industry
from ranked
where rn = 1
