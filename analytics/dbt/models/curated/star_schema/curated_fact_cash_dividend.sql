{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_cash_dividend',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select
        s.security_id,
        s.ex_dividend_date,
        s.dividend,
        s.known_from,
        sec.cik
    from {{ ref('std_ev_cash_dividend') }} as s
    join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.security_id
)

select
    s.security_id,
    {{ listing_key_expr() }} as listing_key,
    {{ company_key_expr() }} as company_key,
    s.ex_dividend_date,
    s.dividend,
    s.known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['s.security_id', 's.ex_dividend_date'], known_from_col='s.known_from') }}
from src as s
{{ resolve_security_at('s', 'security_id', 'ex_dividend_date') }}
{{ resolve_company_at('s', 'cik', 'ex_dividend_date') }}
