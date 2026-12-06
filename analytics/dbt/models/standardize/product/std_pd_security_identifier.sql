{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_pd_security_identifier',
        tags=['layer::standardize', 'domain::product']
    )
}}

with current_tickers_raw as (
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
    from current_tickers_raw _lt
),

first_seen as (
    {{ sharadar_first_seen() }}
),

current_tickers as (
    select
        s.security_id,
        s.first_price_date,
        fs.first_seen_date,
        t.permaticker,
        t.ticker,
        t.figi,
        t.cusips
    from prioritized_tickers t
    join {{ ref('std_pd_security') }} s
      on s.security_id = {{ sharadar_security_id('t.permaticker') }}
    left join first_seen fs
      on fs.security_id = s.security_id
    where t._prio_rn = 1
),

permatickers as (
    select
        security_id,
        'sharadar_permaticker' as scheme,
        cast(permaticker as string) as identifier_value,
        coalesce(first_price_date, first_seen_date) as valid_from,
        cast(null as date) as valid_to,
        case
            when first_price_date is not null then 'assumed_since_ipo'
            else 'first_seen_in_tickers'
        end as valid_from_basis
    from current_tickers
),

figis as (
    select
        security_id,
        'composite_figi' as scheme,
        trim(figi) as identifier_value,
        coalesce(first_price_date, first_seen_date) as valid_from,
        cast(null as date) as valid_to,
        case
            when first_price_date is not null then 'assumed_since_ipo'
            else 'first_seen_in_tickers'
        end as valid_from_basis
    from current_tickers
    where nullif(trim(figi), '') is not null
),

cusips_exploded as (
    select
        security_id,
        first_price_date,
        first_seen_date,
        explode(split(trim(cusips), '\\s+')) as cusip
    from current_tickers
    where nullif(trim(cusips), '') is not null
),

cusips_final as (
    select distinct
        security_id,
        'cusip' as scheme,
        cusip as identifier_value,
        coalesce(first_price_date, first_seen_date) as valid_from,
        cast(null as date) as valid_to,
        case
            when first_price_date is not null then 'assumed_since_ipo'
            else 'first_seen_in_tickers'
        end as valid_from_basis
    from cusips_exploded
    where nullif(cusip, '') is not null
),

listing_ranked as (
    select
        security_id,
        symbol,
        valid_from,
        valid_to,
        known_from_basis as valid_from_basis,
        row_number() over (
            partition by security_id
            order by valid_from desc
        ) as rn
    from {{ ref('std_ar_listing') }}
),

tickers_from_listing as (
    select
        security_id,
        'ticker' as scheme,
        symbol as identifier_value,
        valid_from,
        valid_to,
        valid_from_basis
    from listing_ranked
),

listing_latest as (
    select
        security_id,
        symbol,
        valid_from,
        valid_to
    from listing_ranked
    where rn = 1
),

current_ticker_after_listing as (
    select
        c.security_id,
        'ticker' as scheme,
        trim(c.ticker) as identifier_value,
        l.valid_to as valid_from,
        cast(null as date) as valid_to,
        'current_ticker_after_listing' as valid_from_basis
    from current_tickers c
    join listing_latest l
      on l.security_id = c.security_id
    where l.valid_to is not null
      and c.ticker is not null
      and trim(c.ticker) <> ''
      and trim(c.ticker) <> l.symbol
),

tickers_scheme as (
    select * from tickers_from_listing
    union all
    select * from current_ticker_after_listing
),

unioned as (
    select * from permatickers
    union all
    select * from figis
    union all
    select * from cusips_final
    union all
    select * from tickers_scheme
)

select
    security_id,
    scheme,
    identifier_value,
    valid_from,
    valid_to,
    valid_from_basis
from unioned
