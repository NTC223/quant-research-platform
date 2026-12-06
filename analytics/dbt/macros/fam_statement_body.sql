{% macro fam_statement_body(income_rel, balance_rel, cashflow_rel, security_rel, price_rel, document_rel=none) %}
{%- if document_rel is none -%}
    {%- set document_rel = ref('std_do_financial_report_document') -%}
{%- endif -%}

{%- set income_cols = [
    'revenue', 'cost_of_revenue', 'gross_profit', 'research_and_development_expenses',
    'selling_general_and_administrative_expenses', 'operating_income', 'interest_expense', 'ebitda',
    'income_before_tax', 'income_tax_expense', 'net_income_consolidated', 'net_income_common',
    'eps_basic', 'eps_diluted', 'weighted_average_shs_out', 'weighted_average_shs_out_dil',
    'operating_expenses', 'ebit', 'net_income', 'net_income_from_discontinued_operations'
] -%}
{%- set balance_cols = [
    'total_assets', 'current_assets', 'non_current_assets', 'cash_and_equivalents', 'investments_current',
    'receivables', 'inventory', 'property_plant_equipment_net', 'goodwill_and_intangibles',
    'total_liabilities', 'current_liabilities', 'payables', 'debt_current', 'debt_non_current',
    'equity_parent', 'retained_earnings', 'non_current_liabilities'
] -%}
{%- set cashflow_cols = [
    'operating_cash_flow', 'investing_cash_flow', 'financing_cash_flow', 'capital_expenditure',
    'dividends_paid', 'net_change_in_cash', 'stock_based_compensation', 'depreciation_and_amortization'
] -%}
{%- set statements = [
    ('income', income_rel, income_cols),
    ('balance', balance_rel, balance_cols),
    ('cashflow', cashflow_rel, cashflow_cols)
] -%}

with version_points_raw as (
    select reporting_security_id, fiscal_year, period, known_from
    from {{ income_rel }}
    where period in ('Q1', 'Q2', 'Q3', 'Q4')
    union
    select reporting_security_id, fiscal_year, period, known_from
    from {{ balance_rel }}
    where period in ('Q1', 'Q2', 'Q3', 'Q4')
    union
    select reporting_security_id, fiscal_year, period, known_from
    from {{ cashflow_rel }}
    where period in ('Q1', 'Q2', 'Q3', 'Q4')
),

version_points_joined as (
    select
        vp.reporting_security_id,
        vp.fiscal_year,
        vp.period,
        vp.known_from,
        doc.period_end_date,
        doc.filing_date,
        row_number() over (
            partition by vp.reporting_security_id, vp.fiscal_year, vp.period, vp.known_from
            order by doc.known_from desc
        ) as __doc_rn
    from version_points_raw vp
    join {{ document_rel }} doc
      on  doc.reporting_security_id = vp.reporting_security_id
      and doc.fiscal_year = vp.fiscal_year
      and doc.period = vp.period
      and doc.known_from <= vp.known_from
),

version_points as (
    select
        reporting_security_id,
        fiscal_year,
        period,
        period_end_date,
        filing_date,
        known_from
    from version_points_joined
    where __doc_rn = 1
),

{% for alias, rel, cols in statements %}
{{ alias }}_ranked as (
    select
        vp.reporting_security_id,
        vp.fiscal_year,
        vp.period,
        vp.period_end_date,
        vp.filing_date,
        vp.known_from,
        {%- for c in cols %}
        v.{{ c }},
        {%- endfor %}
        row_number() over (
            partition by vp.reporting_security_id, vp.fiscal_year, vp.period, vp.period_end_date, vp.known_from
            order by v.known_from desc
        ) as __version_rn
    from version_points vp
    join {{ rel }} v
      on  v.reporting_security_id = vp.reporting_security_id
      and v.fiscal_year = vp.fiscal_year
      and v.period = vp.period
      and v.known_from <= vp.known_from
),

{% endfor %}
merged as (
    select
        i.reporting_security_id,
        rep.cik,
        i.fiscal_year,
        i.period,
        i.period_end_date,
        i.filing_date,
        i.known_from,
        {%- for c in income_cols %}
        i.{{ c }},
        {%- endfor %}
        {%- for c in balance_cols %}
        b.{{ c }},
        {%- endfor %}
        {%- for c in cashflow_cols %}
        c.{{ c }}{{ "," if not loop.last else "" }}
        {%- endfor %}
    from income_ranked i
    join {{ security_rel }} rep
      on rep.security_id = i.reporting_security_id
    join balance_ranked b
      on  b.reporting_security_id = i.reporting_security_id
      and b.fiscal_year = i.fiscal_year
      and b.period = i.period
      and b.period_end_date = i.period_end_date
      and b.known_from = i.known_from
      and b.__version_rn = 1
    join cashflow_ranked c
      on  c.reporting_security_id = i.reporting_security_id
      and c.fiscal_year = i.fiscal_year
      and c.period = i.period
      and c.period_end_date = i.period_end_date
      and c.known_from = i.known_from
      and c.__version_rn = 1
    where i.__version_rn = 1
),

joined as (
    select
        s.security_id,
        m.cik,
        m.fiscal_year,
        m.period,
        m.period_end_date,
        m.filing_date,
        m.known_from,
        m.reporting_security_id,
        {%- for c in income_cols + balance_cols + cashflow_cols %}
        m.{{ c }},
        {%- endfor %}
        min(case when m.reporting_security_id = s.security_id then m.known_from end) over (
            partition by s.security_id
        ) as first_own_known_from
    from merged m
    join {{ security_rel }} s
      on s.cik = m.cik
),

filtered as (
    select
        j.security_id,
        j.cik,
        j.fiscal_year,
        j.period,
        j.period_end_date,
        j.filing_date,
        j.known_from,
        j.reporting_security_id,
        {%- for c in income_cols + balance_cols + cashflow_cols %}
        j.{{ c }},
        {%- endfor %}
        row_number() over (
            partition by j.security_id, j.period_end_date, j.known_from
            order by
                case when j.reporting_security_id = j.security_id then 0 else 1 end,
                j.reporting_security_id
        ) as __dup_rn
    from joined j
    where j.reporting_security_id = j.security_id
       or j.first_own_known_from is null
       or j.known_from < j.first_own_known_from
),

expanded as (
    select
        f.security_id,
        f.cik,
        f.fiscal_year,
        f.period,
        f.period_end_date,
        f.filing_date,
        f.known_from,
        {%- for c in income_cols + balance_cols + cashflow_cols %}
        f.{{ c }}{{ "," if not loop.last else "" }}
        {%- endfor %}
    from filtered f
    where f.__dup_rn = 1
),

split_events as (
    select security_id, date as ex_date, 1.0 / split as price_factor
    from {{ price_rel }}
    where split is not null and split > 0
),

split_basis as (
    select
        e.security_id,
        e.period_end_date,
        e.known_from,
        coalesce(exp(sum(ln(se.price_factor))), 1.0) as split_factor_after_anchor
    from expanded e
    left join split_events se
      on  se.security_id = e.security_id
      and se.ex_date > e.period_end_date
    group by e.security_id, e.period_end_date, e.known_from
)

select
    e.*,
    e.eps_basic * b.split_factor_after_anchor                       as eps_basic_adj,
    e.eps_diluted * b.split_factor_after_anchor                     as eps_diluted_adj,
    e.weighted_average_shs_out / b.split_factor_after_anchor        as shares_basic_adj,
    e.weighted_average_shs_out_dil / b.split_factor_after_anchor    as shares_diluted_adj
from expanded e
join split_basis b
  on  b.security_id = e.security_id
  and b.period_end_date = e.period_end_date
  and b.known_from = e.known_from

{% endmacro %}


{% macro fam_share_count_body(share_count_rel, security_rel, price_rel) %}

with share_with_cik as (
    select
        rep.cik,
        o.reporting_security_id,
        o.observation_date,
        o.filing_date,
        o.known_from,
        o.outstanding_shares,
        o.share_factor
    from {{ share_count_rel }} o
    join {{ security_rel }} rep
      on rep.security_id = o.reporting_security_id
),

joined as (
    select
        s.security_id,
        o.cik,
        o.reporting_security_id,
        o.observation_date,
        o.filing_date,
        o.known_from,
        o.outstanding_shares,
        o.share_factor,
        min(case when o.reporting_security_id = s.security_id then o.known_from end) over (
            partition by s.security_id
        ) as first_own_known_from
    from share_with_cik o
    join {{ security_rel }} s
      on s.cik = o.cik
),

filtered as (
    select
        j.security_id,
        j.cik,
        j.reporting_security_id,
        j.observation_date,
        j.filing_date,
        j.known_from,
        j.outstanding_shares,
        j.share_factor,
        row_number() over (
            partition by j.security_id, j.observation_date, j.known_from
            order by
                case when j.reporting_security_id = j.security_id then 0 else 1 end,
                j.reporting_security_id
        ) as __dup_rn
    from joined j
    where j.reporting_security_id = j.security_id
       or j.first_own_known_from is null
       or j.known_from < j.first_own_known_from
),

expanded as (
    select
        f.security_id,
        f.cik,
        f.observation_date,
        f.filing_date,
        f.known_from,
        f.outstanding_shares,
        case
            when f.security_id = f.reporting_security_id then f.share_factor
            when f.share_factor = 1 then f.share_factor
            else null
        end as share_factor
    from filtered f
    where f.__dup_rn = 1
),

split_events as (
    select security_id, date as ex_date, 1.0 / split as price_factor
    from {{ price_rel }}
    where split is not null and split > 0
),

split_basis as (
    select
        e.security_id,
        e.observation_date,
        e.known_from,
        coalesce(exp(sum(ln(se.price_factor))), 1.0) as split_factor_after_anchor
    from expanded e
    left join split_events se
      on  se.security_id = e.security_id
      and se.ex_date > e.filing_date
    group by e.security_id, e.observation_date, e.known_from
)

select
    e.security_id,
    e.cik,
    e.observation_date,
    e.filing_date,
    e.known_from,
    e.outstanding_shares,
    e.outstanding_shares / b.split_factor_after_anchor               as shares_outstanding_adj,
    e.share_factor
from expanded e
join split_basis b
  on  b.security_id = e.security_id
  and b.observation_date = e.observation_date
  and b.known_from = e.known_from

{% endmacro %}
