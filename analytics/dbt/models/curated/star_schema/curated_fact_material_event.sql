{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_material_event',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_ev_material_event') }}
),

resolved as (
    select
        s.cik,
        {{ company_key_expr('_co') }} as company_key,
        s.filing_date,
        s.event_code,
        s.known_from
    from src as s
    {{ resolve_company_at('s', 'cik', 'filing_date') }}
)

select
    cik,
    company_key,
    filing_date,
    event_code,
    known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['cik', 'filing_date', 'event_code']) }}
from resolved
