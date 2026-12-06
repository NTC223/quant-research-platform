{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_cash_flow',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_ac_cash_flow_statement') }}
),

doc_matches as (
    select
        s.reporting_security_id,
        s.fiscal_year,
        s.period,
        s.operating_cash_flow,
        s.investing_cash_flow,
        s.financing_cash_flow,
        s.capital_expenditure,
        s.net_business_acquisitions,
        s.net_investment_acquisitions,
        s.net_debt_issuance,
        s.net_equity_issuance,
        s.dividends_paid,
        s.fx_effect_on_cash,
        s.net_change_in_cash,
        s.stock_based_compensation,
        s.depreciation_and_amortization,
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
    m.operating_cash_flow,
    m.investing_cash_flow,
    m.financing_cash_flow,
    m.capital_expenditure,
    m.net_business_acquisitions,
    m.net_investment_acquisitions,
    m.net_debt_issuance,
    m.net_equity_issuance,
    m.dividends_paid,
    m.fx_effect_on_cash,
    m.net_change_in_cash,
    m.stock_based_compensation,
    m.depreciation_and_amortization,
    m.known_from,
    {{ company_key_expr() }} as company_key,
    current_timestamp as loaded_at,
    {{ version_chain(['m.reporting_security_id', 'm.fiscal_year', 'm.period'], known_from_col='m.known_from') }}
from matched as m
{{ resolve_company_at('m', 'cik', 'doc_filing_date') }}
