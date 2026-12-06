{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_symbol_change',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_ev_symbol_change_event') }}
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
        s.change_date,
        s.old_symbol,
        s.new_symbol,
        s.known_from
    from src_with_cik as s
    {{ resolve_security_at('s', 'security_id', 'change_date') }}
    {{ resolve_company_at('s', 'cik', 'change_date') }}
)

select
    security_id,
    listing_key,
    company_key,
    change_date,
    old_symbol,
    new_symbol,
    known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['security_id', 'change_date']) }}
from resolved
