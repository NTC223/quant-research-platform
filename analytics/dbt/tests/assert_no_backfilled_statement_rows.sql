with statement_rows as (
    select 'income_statement' as source_table, reporting_security_id, fiscal_year, period, known_from
    from {{ ref('std_ac_income_statement') }}
    union all
    select 'balance_sheet_statement' as source_table, reporting_security_id, fiscal_year, period, known_from
    from {{ ref('std_ac_balance_sheet_statement') }}
    union all
    select 'cash_flow_statement' as source_table, reporting_security_id, fiscal_year, period, known_from
    from {{ ref('std_ac_cash_flow_statement') }}
),

statements_asof as (
    select
        s.source_table,
        s.reporting_security_id,
        s.fiscal_year,
        s.period,
        s.known_from,
        doc.period_end_date,
        row_number() over (
            partition by s.source_table, s.reporting_security_id, s.fiscal_year, s.period, s.known_from
            order by doc.known_from desc
        ) as __doc_rn
    from statement_rows s
    join {{ ref('std_do_financial_report_document') }} doc
      on  doc.reporting_security_id = s.reporting_security_id
      and doc.fiscal_year = s.fiscal_year
      and doc.period = s.period
      and doc.known_from <= s.known_from
),

statements as (
    select
        source_table,
        reporting_security_id,
        fiscal_year,
        period,
        known_from,
        period_end_date
    from statements_asof
    where __doc_rn = 1
),

security as (
    select security_id, cik, first_price_date, last_price_date
    from {{ ref('std_pd_security') }}
),

holders as (
    select distinct
        s.source_table,
        s.reporting_security_id,
        sec.cik,
        case when s.period = 'FY' then 'ARY' else 'ARQ' end as dimension,
        s.period_end_date,
        sec.first_price_date,
        sec.last_price_date
    from statements s
    join security sec
      on sec.security_id = s.reporting_security_id
)

select mine.source_table, mine.reporting_security_id, mine.dimension, mine.period_end_date
from holders mine
join holders sib
  on sib.source_table = mine.source_table
 and sib.cik = mine.cik
 and sib.reporting_security_id <> mine.reporting_security_id
 and sib.dimension = mine.dimension
 and sib.period_end_date = mine.period_end_date
where mine.period_end_date < mine.first_price_date
  and mine.period_end_date between sib.first_price_date and coalesce(sib.last_price_date, date '9999-12-31')
