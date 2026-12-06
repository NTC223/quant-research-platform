{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_income_statement',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_ac_income_statement') }}
),

doc_matches as (
    select
        s.reporting_security_id,
        s.fiscal_year,
        s.period,
        s.revenue,
        s.cost_of_revenue,
        s.gross_profit,
        s.research_and_development_expenses,
        s.selling_general_and_administrative_expenses,
        s.operating_expenses,
        s.operating_income,
        s.interest_expense,
        s.ebit,
        s.ebitda,
        s.income_before_tax,
        s.income_tax_expense,
        s.net_income_consolidated,
        s.net_income_noncontrolling,
        s.net_income,
        s.preferred_dividends_impact,
        s.net_income_common,
        s.net_income_from_discontinued_operations,
        s.eps_basic,
        s.eps_diluted,
        s.weighted_average_shs_out,
        s.weighted_average_shs_out_dil,
        s.dividends_per_share,
        s.known_from,
        doc.filing_date as doc_filing_date,
        doc.known_from as doc_known_from,
        sec.cik,
        row_number() over (
            partition by s.reporting_security_id, s.fiscal_year, s.period, s.known_from
            order by doc.known_from desc
        ) as __doc_rn
    from src as s
    join {{ ref('std_do_financial_report_document') }} as doc
      on doc.reporting_security_id = s.reporting_security_id
     and doc.fiscal_year = s.fiscal_year
     and doc.period = s.period
     and doc.known_from <= s.known_from
    join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.reporting_security_id
),

matched as (
    select *
    from doc_matches
    where __doc_rn = 1
)

select
    m.reporting_security_id,
    {{ surrogate_key(['m.reporting_security_id', 'm.fiscal_year', 'm.period', 'm.doc_known_from']) }} as document_key,
    m.fiscal_year,
    m.period,
    m.revenue,
    m.cost_of_revenue,
    m.gross_profit,
    m.research_and_development_expenses,
    m.selling_general_and_administrative_expenses,
    m.operating_expenses,
    m.operating_income,
    m.interest_expense,
    m.ebit,
    m.ebitda,
    m.income_before_tax,
    m.income_tax_expense,
    m.net_income_consolidated,
    m.net_income_noncontrolling,
    m.net_income,
    m.preferred_dividends_impact,
    m.net_income_common,
    m.net_income_from_discontinued_operations,
    m.eps_basic,
    m.eps_diluted,
    m.weighted_average_shs_out,
    m.weighted_average_shs_out_dil,
    m.dividends_per_share,
    m.known_from,
    {{ company_key_expr() }} as company_key,
    current_timestamp as loaded_at,
    {{ version_chain(['m.reporting_security_id', 'm.fiscal_year', 'm.period'], known_from_col='m.known_from') }}
from matched as m
{{ resolve_company_at('m', 'cik', 'doc_filing_date') }}
