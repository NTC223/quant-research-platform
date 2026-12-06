{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_balance_sheet',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_ac_balance_sheet_statement') }}
),

doc_matches as (
    select
        s.reporting_security_id,
        s.fiscal_year,
        s.period,
        s.total_assets,
        s.current_assets,
        s.non_current_assets,
        s.cash_and_equivalents,
        s.investments,
        s.investments_current,
        s.investments_non_current,
        s.receivables,
        s.inventory,
        s.property_plant_equipment_net,
        s.goodwill_and_intangibles,
        s.tax_assets,
        s.total_liabilities,
        s.current_liabilities,
        s.non_current_liabilities,
        s.payables,
        s.deferred_revenue,
        s.deposits,
        s.total_debt,
        s.debt_current,
        s.debt_non_current,
        s.tax_liabilities,
        s.equity_parent,
        s.retained_earnings,
        s.accumulated_other_comprehensive_income,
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
    m.total_assets,
    m.current_assets,
    m.non_current_assets,
    m.cash_and_equivalents,
    m.investments,
    m.investments_current,
    m.investments_non_current,
    m.receivables,
    m.inventory,
    m.property_plant_equipment_net,
    m.goodwill_and_intangibles,
    m.tax_assets,
    m.total_liabilities,
    m.current_liabilities,
    m.non_current_liabilities,
    m.payables,
    m.deferred_revenue,
    m.deposits,
    m.total_debt,
    m.debt_current,
    m.debt_non_current,
    m.tax_liabilities,
    m.equity_parent,
    m.retained_earnings,
    m.accumulated_other_comprehensive_income,
    m.known_from,
    {{ company_key_expr() }} as company_key,
    current_timestamp as loaded_at,
    {{ version_chain(['m.reporting_security_id', 'm.fiscal_year', 'm.period'], known_from_col='m.known_from') }}
from matched as m
{{ resolve_company_at('m', 'cik', 'doc_filing_date') }}
