{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_financial_report_document',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select
        d.reporting_security_id,
        sec.cik,
        d.fiscal_year,
        d.period,
        d.filing_date,
        d.period_end_date,
        d.calendar_date,
        d.reported_currency,
        d.report_dimension,
        d.known_from
    from {{ ref('std_do_financial_report_document') }} d
    join {{ ref('std_pd_security') }} sec
      on sec.security_id = d.reporting_security_id
)

select
    {{ surrogate_key(['src.reporting_security_id', 'src.fiscal_year', 'src.period', 'src.known_from']) }} as document_key,
    src.reporting_security_id,
    src.cik,
    src.fiscal_year,
    src.period,
    src.filing_date,
    src.period_end_date,
    src.calendar_date,
    src.reported_currency,
    src.report_dimension,
    src.known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['src.reporting_security_id', 'src.fiscal_year', 'src.period'], known_from_col='src.known_from') }},
    {{ company_key_expr() }} as company_key
from src
{{ resolve_company_at('src', 'cik', 'filing_date', first_version_fallback=true) }}
