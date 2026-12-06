{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_stock_split',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select
        s.security_id,
        s.split_effective_date,
        s.numerator,
        s.denominator,
        s.known_from,
        sec.cik
    from {{ ref('std_ev_stock_split') }} as s
    join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.security_id
)

select
    s.security_id,
    {{ listing_key_expr() }} as listing_key,
    {{ company_key_expr() }} as company_key,
    s.split_effective_date,
    s.numerator,
    s.denominator,
    s.known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['s.security_id', 's.split_effective_date'], known_from_col='s.known_from') }}
from src as s
{{ resolve_security_at('s', 'security_id', 'split_effective_date') }}
{{ resolve_company_at('s', 'cik', 'split_effective_date') }}
