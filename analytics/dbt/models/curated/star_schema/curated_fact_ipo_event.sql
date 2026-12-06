{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_ipo_event',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_ev_ipo_event') }}
),

src_with_cik as (
    select
        s.*,
        sec.cik
    from src as s
    left join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.security_id
),

resolved as (
    select
        s.security_id,
        {{ listing_key_expr('_sec') }} as listing_key,
        {{ company_key_expr('_co') }} as company_key,
        s.listing_date,
        s.vendor_market_cap,
        s.known_from
    from src_with_cik as s
    {{ resolve_security_at('s', 'security_id', 'listing_date', first_version_fallback=true) }}
    {{ resolve_company_at('s', 'cik', 'listing_date', first_version_fallback=true) }}
)

select
    security_id,
    listing_key,
    company_key,
    listing_date,
    vendor_market_cap,
    known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['security_id', 'listing_date']) }}
from resolved
