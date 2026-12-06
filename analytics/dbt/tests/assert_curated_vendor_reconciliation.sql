{{ config(severity='warn') }}
with vendor_ratio_asof as (
    select
        v.reporting_security_id as security_id,
        v.known_from as date,
        v.vendor_grossmargin,
        v.vendor_currentratio,
        v.vendor_pb,
        doc.period_end_date,
        row_number() over (
            partition by v.reporting_security_id, v.fiscal_year, v.period, v.known_from
            order by doc.known_from desc
        ) as __doc_rn
    from {{ ref('std_ac_vendor_financial_metric') }} v
    join {{ ref('std_do_financial_report_document') }} doc
      on  doc.reporting_security_id = v.reporting_security_id
      and doc.fiscal_year = v.fiscal_year
      and doc.period = v.period
      and doc.known_from <= v.known_from
    where v.period in ('Q1', 'Q2', 'Q3', 'Q4')
),

vendor_ratio as (
    select
        security_id,
        date,
        period_end_date,
        vendor_grossmargin,
        vendor_currentratio,
        vendor_pb
    from vendor_ratio_asof
    where __doc_rn = 1
),

ours as (
    select f.date, f.security_id, f.statement_period_end_date, r.gross_margin, r.current_ratio, r.pb_ratio
    from {{ ref('__fam_fundamental') }} f
    join {{ ref('__fam_ratios') }} r on r.date = f.date and r.security_id = f.security_id
),

paired as (
    select o.gross_margin, o.current_ratio, o.pb_ratio, v.vendor_grossmargin, v.vendor_currentratio, v.vendor_pb
    from ours o
    join vendor_ratio v
      on  v.security_id = o.security_id
      and v.date = o.date
      and v.period_end_date = o.statement_period_end_date
),

market_cap_paired as (
    select r.market_cap, m.market_cap as vendor_market_cap
    from {{ ref('__fam_ratios') }} r
    join {{ ref('std_ac_valuation_metric') }} m
      on m.security_id = r.security_id and m.trade_date = r.date
    where r.market_cap is not null and m.market_cap > 0
),

checks as (
    select 'market_cap' as metric, count(*) as compared,
           sum(case when abs(market_cap / vendor_market_cap - 1) > 0.02 then 1 else 0 end) as mismatched
    from market_cap_paired
    union all
    select 'gross_margin', count(*),
           sum(case when abs(gross_margin - vendor_grossmargin) > 0.001 then 1 else 0 end)
    from paired where gross_margin is not null and vendor_grossmargin is not null
    union all
    select 'current_ratio', count(*),
           sum(case when abs(current_ratio / vendor_currentratio - 1) > 0.01 then 1 else 0 end)
    from paired where current_ratio is not null and vendor_currentratio > 0
    union all
    select 'pb_ratio', count(*),
           sum(case when abs(pb_ratio / vendor_pb - 1) > 0.05 then 1 else 0 end)
    from paired where pb_ratio is not null and vendor_pb > 0
)

select metric, compared, mismatched, mismatched / compared as mismatch_rate
from checks
where mismatched > 0.05 * compared
