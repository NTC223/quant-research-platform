{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_vendor_financial_metric',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select
        s.*,
        doc.filing_date,
        doc.known_from as doc_known_from,
        row_number() over (
            partition by s.reporting_security_id, s.fiscal_year, s.period, s.known_from
            order by doc.known_from desc
        ) as __doc_rn
    from {{ ref('std_ac_vendor_financial_metric') }} as s
    left join {{ ref('std_do_financial_report_document') }} as doc
      on doc.reporting_security_id = s.reporting_security_id
     and doc.fiscal_year = s.fiscal_year
     and doc.period = s.period
     and doc.known_from <= s.known_from
),

doc_resolved as (
    select
        s.*,
        sec.cik
    from src as s
    left join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.reporting_security_id
    where s.__doc_rn = 1
),

resolved as (
    select
        d.reporting_security_id,
        {{ surrogate_key(['d.reporting_security_id', 'd.fiscal_year', 'd.period', 'd.doc_known_from']) }} as document_key,
        {{ company_key_expr('_co') }} as company_key,
        d.fiscal_year,
        d.period,
        d.vendor_assetsavg,
        d.vendor_assetturnover,
        d.vendor_bvps,
        d.vendor_cashnequsd,
        d.vendor_currentratio,
        d.vendor_de,
        d.vendor_debtusd,
        d.vendor_divyield,
        d.vendor_ebitdamargin,
        d.vendor_ebitdausd,
        d.vendor_ebitusd,
        d.vendor_epsusd,
        d.vendor_equityavg,
        d.vendor_equityusd,
        d.vendor_ev,
        d.vendor_evebit,
        d.vendor_evebitda,
        d.vendor_fcf,
        d.vendor_fcfps,
        d.vendor_fxusd,
        d.vendor_grossmargin,
        d.vendor_invcap,
        d.vendor_invcapavg,
        d.vendor_marketcap,
        d.vendor_netinccmnusd,
        d.vendor_netmargin,
        d.vendor_payoutratio,
        d.vendor_pb,
        d.vendor_pe,
        d.vendor_pe1,
        d.vendor_price,
        d.vendor_ps,
        d.vendor_ps1,
        d.vendor_revenueusd,
        d.vendor_roa,
        d.vendor_roe,
        d.vendor_roic,
        d.vendor_ros,
        d.vendor_sharefactor,
        d.vendor_sps,
        d.vendor_tangibles,
        d.vendor_tbvps,
        d.vendor_workingcapital,
        d.known_from
    from doc_resolved as d
    {{ resolve_company_at('d', 'cik', 'filing_date') }}
)

select
    reporting_security_id,
    document_key,
    company_key,
    fiscal_year,
    period,
    vendor_assetsavg,
    vendor_assetturnover,
    vendor_bvps,
    vendor_cashnequsd,
    vendor_currentratio,
    vendor_de,
    vendor_debtusd,
    vendor_divyield,
    vendor_ebitdamargin,
    vendor_ebitdausd,
    vendor_ebitusd,
    vendor_epsusd,
    vendor_equityavg,
    vendor_equityusd,
    vendor_ev,
    vendor_evebit,
    vendor_evebitda,
    vendor_fcf,
    vendor_fcfps,
    vendor_fxusd,
    vendor_grossmargin,
    vendor_invcap,
    vendor_invcapavg,
    vendor_marketcap,
    vendor_netinccmnusd,
    vendor_netmargin,
    vendor_payoutratio,
    vendor_pb,
    vendor_pe,
    vendor_pe1,
    vendor_price,
    vendor_ps,
    vendor_ps1,
    vendor_revenueusd,
    vendor_roa,
    vendor_roe,
    vendor_roic,
    vendor_ros,
    vendor_sharefactor,
    vendor_sps,
    vendor_tangibles,
    vendor_tbvps,
    vendor_workingcapital,
    known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['reporting_security_id', 'fiscal_year', 'period']) }}
from resolved
