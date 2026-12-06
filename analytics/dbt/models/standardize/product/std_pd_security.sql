{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_pd_security',
        tags=['layer::standardize', 'domain::product']
    )
}}

with latest_tickers as (
    {{ sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table']) }}
),

prioritized_tickers as (
    select
        _lt.*,
        row_number() over (
            partition by _lt.permaticker
            order by case _lt.source_table
                when 'SEP' then 1
                when 'SFP' then 2
                when 'SF3B' then 3
                when 'SF2' then 4
                when 'SF1' then 5
                else 6
            end
        ) as _prio_rn
    from latest_tickers _lt
),

current_tickers as (
    select *
    from prioritized_tickers
    where _prio_rn = 1
),

staged as (
    select
        t.permaticker,
        t.ticker,
        t.name,
        t.category,
        t.isdelisted,
        t.currency,
        t.secfilings,
        t.siccode,
        t.firstpricedate,
        t.lastpricedate,
        t.firstquarter,
        {{ sharadar_security_id('t.permaticker') }} as security_id
    from current_tickers t
)

select
    security_id,
    coalesce(nullif(regexp_extract(secfilings, 'CIK=([0-9]+)', 1), ''), concat('NOCIK-', security_id)) as cik,
    name as security_name,
    category as issuer_category,
    (category not like '%Secondary Class') as is_primary_class,
    (isdelisted = 'Y') as is_delisted,
    currency as price_currency,
    firstpricedate as first_price_date,
    lastpricedate as last_price_date,
    firstquarter as first_quarter
from staged
