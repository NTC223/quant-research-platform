{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_delisting',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select
        s.security_id,
        s.delisted_date,
        s.delisting_reason,
        s.vendor_market_cap,
        s.known_from,
        sec.cik
    from {{ ref('std_ev_delisting_event') }} as s
    join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.security_id
)

select
    s.security_id,
    {{ listing_key_expr() }} as listing_key,
    {{ company_key_expr() }} as company_key,
    s.delisted_date,
    s.delisting_reason,
    s.vendor_market_cap,
    s.known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['s.security_id', 's.delisted_date'], known_from_col='s.known_from') }}
from src as s
{{ resolve_security_at('s', 'security_id', 'delisted_date') }}
{{ resolve_company_at('s', 'cik', 'delisted_date') }}
