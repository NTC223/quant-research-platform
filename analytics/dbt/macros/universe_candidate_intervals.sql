{% macro universe_candidate_intervals(tickers_rel) %}
{%- set universe = var('universe', none) -%}
{%- if universe is none -%}
    {%- if execute -%}
        {{ exceptions.raise_compiler_error("Thiếu var `universe`. Chạy: VARS=$(python -m pipelines.modeling.universe_vars) rồi truyền --vars \"$VARS\" cho dbt.") }}
    {%- endif -%}
{%- endif -%}
{%- set window_years = universe['window_years'] if universe else 10 -%}

with sep_tickers as (
    select
        t.permaticker,
        t.category,
        t.siccode,
        t.lastpricedate,
        t.valid_from_run,
        t.valid_to_run,
        row_number() over (
            partition by t.permaticker
            order by t.valid_from_run asc
        ) as __ver_rn
    from {{ tickers_rel }} t
    where t.source_table = 'SEP'
),

version_intervals as (
    select
        {{ sharadar_security_id('t.permaticker') }} as security_id,
        case
            when t.__ver_rn = 1 then date '1900-01-01'
            else t.valid_from_run
        end as candidate_from,
        case
            when t.valid_to_run is null then date_add(add_months(t.lastpricedate, 12 * {{ window_years }}), 1)
            else least(t.valid_to_run, date_add(add_months(t.lastpricedate, 12 * {{ window_years }}), 1))
        end as candidate_to
    from sep_tickers t
    where {{ universe_category_and_sic('t') }}
      and t.lastpricedate is not null
),

valid_intervals as (
    select
        security_id,
        candidate_from,
        candidate_to
    from version_intervals
    where candidate_to is null or candidate_to > candidate_from
),

island_starts as (
    select
        security_id,
        candidate_from,
        candidate_to,
        case
            when max(candidate_to) over (
                partition by security_id
                order by candidate_from asc, candidate_to asc
                rows between unbounded preceding and 1 preceding
            ) >= candidate_from then 0
            else 1
        end as is_new_island
    from valid_intervals
),

island_groups as (
    select
        security_id,
        candidate_from,
        candidate_to,
        sum(is_new_island) over (
            partition by security_id
            order by candidate_from asc, candidate_to asc
            rows between unbounded preceding and current row
        ) as island_id
    from island_starts
)

select
    security_id,
    min(candidate_from) as candidate_from,
    case
        when count(case when candidate_to is null then 1 end) > 0 then null
        else max(candidate_to)
    end as candidate_to
from island_groups
group by security_id, island_id
{% endmacro %}
