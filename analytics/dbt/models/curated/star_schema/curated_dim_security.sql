{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_security',
        tags=['layer::curated', 'star_table']
    )
}}

with listing_ranked as (
    select
        security_id,
        symbol,
        row_number() over (
            partition by security_id
            order by valid_from desc, known_from desc
        ) as rn
    from {{ ref('std_ar_listing') }}
),

latest_listing as (
    select
        security_id,
        symbol as current_symbol
    from listing_ranked
    where rn = 1
),

sec as (
    select * from {{ ref('std_pd_security') }}
)

select
    s.security_id,
    l.current_symbol,
    s.cik,
    s.security_name,
    s.issuer_category,
    s.is_primary_class,
    s.is_delisted,
    s.price_currency,
    s.first_price_date,
    s.last_price_date,
    current_timestamp as loaded_at,
    s.first_quarter
from sec s
left join latest_listing l on l.security_id = s.security_id
