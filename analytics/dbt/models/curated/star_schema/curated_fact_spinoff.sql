{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_spinoff',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_ev_spinoff') }}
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
        s.spinoff_date,
        s.spunoff_symbol,
        s.spunoff_name,
        s.spinoff_ratio,
        s.spinoff_value_per_share,
        s.known_from
    from src_with_cik as s
    {{ resolve_security_at('s', 'security_id', 'spinoff_date') }}
    {{ resolve_company_at('s', 'cik', 'spinoff_date') }}
)

select
    security_id,
    listing_key,
    company_key,
    spinoff_date,
    spunoff_symbol,
    spunoff_name,
    spinoff_ratio,
    spinoff_value_per_share,
    known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['security_id', 'spinoff_date', 'spunoff_symbol']) }}
from resolved
