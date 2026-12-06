{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_earnings_announcement',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select
        cik,
        announcement_date as filing_date,
        known_from
    from {{ earnings_announcement_rows() }}
)

select
    s.cik,
    {{ company_key_expr() }} as company_key,
    s.filing_date,
    s.known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['s.cik', 's.filing_date'], known_from_col='s.known_from') }}
from src as s
{{ resolve_company_at('s', 'cik', 'filing_date') }}
