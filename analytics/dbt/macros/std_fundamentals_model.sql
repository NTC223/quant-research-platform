{% macro sharadar_fundamentals_rows(dimensions, with_split_factor=false, drop_backfilled=true) %}
_sfr_live as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_fundamentals')) }}
),

_sfr_src as (
    select *
    from _sfr_live
    where dimension in ({% for value in dimensions %}'{{ value }}'{% if not loop.last %}, {% endif %}{% endfor %})
      and ticker is not null
      and date is not null
      and reportperiod is not null
      and fiscalperiod is not null
      and date >= reportperiod
),

{{ resolve_permaticker('_sfr_src', 'SF1') }},

_sfr_security as (
    select security_id, first_price_date, last_price_date
    from {{ ref('std_pd_security') }}
),

_sfr_period_holders as (
    select distinct
        r.security_id,
        r.cik,
        r.dimension,
        r.reportperiod,
        s.first_price_date,
        s.last_price_date
    from _rpm_resolved r
    join _sfr_security s
      on s.security_id = r.security_id
),

_sfr_backfilled as (
    select distinct
        mine.security_id,
        mine.dimension,
        mine.reportperiod
    from _sfr_period_holders mine
    join _sfr_period_holders sib
      on sib.cik = mine.cik
     and sib.security_id <> mine.security_id
     and sib.dimension = mine.dimension
     and sib.reportperiod = mine.reportperiod
    where mine.reportperiod < mine.first_price_date
      and mine.reportperiod between sib.first_price_date and coalesce(sib.last_price_date, date '9999-12-31')
),

_sfr_kept as (
    select r.*
    from _rpm_resolved r
    {%- if drop_backfilled %}
    left anti join _sfr_backfilled b
      on b.security_id = r.security_id
     and b.dimension = r.dimension
     and b.reportperiod = r.reportperiod
    {%- endif %}
),


{%- if with_split_factor %}
{{ raw_basis_factor('_sfr_kept', 'permaticker', 'reportperiod', 'run_date', 'on_or_before', 'period') }},
{{ raw_basis_factor('_rbf_period_out', 'permaticker', 'date', 'run_date', 'on_or_before', 'filing', requests_cte='_sfr_kept') }},

_sfr_rows as (
    select * from _rbf_filing_out
)
{%- else %}

_sfr_rows as (
    select * from _sfr_kept
)
{%- endif %}
{% endmacro %}

{% macro std_fundamentals_model(columns, raw_basis={}, drop_backfilled=true, is_document=false) %}
{%- set _sfm_base = ['period_end_date', 'calendar_date', 'reported_currency'] -%}
{%- set _sfm_fingerprint = [] -%}
{%- for name in _sfm_base %}
{%- do _sfm_fingerprint.append(name) -%}
{%- endfor %}
{%- for name in columns %}
{%- do _sfm_fingerprint.append(name) -%}
{%- endfor %}
{%- for name in raw_basis %}
{%- do _sfm_fingerprint.append(name) -%}
{%- endfor %}
with {{ sharadar_fundamentals_rows(
    dimensions=['ARQ', 'ARY'],
    with_split_factor=(raw_basis | length > 0),
    drop_backfilled=drop_backfilled
) }},

_sfm_mapped as (
    select
        security_id as reporting_security_id,
        cik,
        cast(split(fiscalperiod, '-')[0] as int) as fiscal_year,
        split(fiscalperiod, '-')[1] as period,
        date as filing_date,
        reportperiod as period_end_date,
        calendardate as calendar_date,
        ticker_currency as reported_currency,
        {%- for name, expression in columns.items() %}
        {{ expression }} as {{ name }},
        {%- endfor %}
        {%- for name, spec in raw_basis.items() %}
        cast({{ to_raw_basis(spec[0], spec[1], spec[2] ~ '_close', spec[2] ~ '_closeunadj') }} as {{ spec[3] }}) as {{ name }},
        {%- endfor %}
        run_date,
        mode,
        requested_at,
        landing_key
    from _sfr_rows
),

{{ bitemporal_version_chain(
    source_cte='_sfm_mapped',

    key_cols=['reporting_security_id', 'fiscal_year', 'period', 'filing_date'],
    fingerprint_cols=_sfm_fingerprint,
    fingerprint_excluded_cols=['cik'],
    first_known_from_expr='filing_date',
    publication=var('publication')['sharadar.fundamentals']
) }},

{{ drop_superseded_filing_versions(
    source_cte='_bvc_versioned',
    period_key_cols=['reporting_security_id', 'fiscal_year', 'period'],
    output_cte='_sfm_live_versions'
) }},

_sfm_collision_ranked as (
    select
        *,
        row_number() over (
            partition by reporting_security_id, fiscal_year, period, known_from
            order by filing_date desc, source_run_date desc
        ) as _sfm_rn
    from _sfm_live_versions
)

select
    reporting_security_id,
{%- if is_document %}
    fiscal_year,
    period,
    filing_date,
    period_end_date,
    calendar_date,
    reported_currency,
    {%- for name in columns %}
    {{ name }},
    {%- endfor %}
{%- else %}
    fiscal_year,
    period,
    {%- for name in columns %}
    {{ name }},
    {%- endfor %}
    {%- for name in raw_basis %}
    {{ name }},
    {%- endfor %}
{%- endif %}
    source_run_date,
    known_from,
    known_from_basis
from _sfm_collision_ranked
where _sfm_rn = 1
{% endmacro %}
