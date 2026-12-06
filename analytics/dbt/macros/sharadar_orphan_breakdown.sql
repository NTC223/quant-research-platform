{% macro sharadar_orphan_breakdown() %}
{%- set facts = [
    {'name': 'stocks', 'threshold': 0.01},
    {'name': 'daily', 'threshold': 0.01},
    {'name': 'fundamentals', 'threshold': 0.01},
    {'name': 'actions', 'threshold': 0.01},
    {'name': 'events', 'threshold': 0.01},
    {'name': 'insiders', 'threshold': 0.01},
    {'name': 'sp500', 'threshold': 0.01},
    {'name': 'holdings_ticker', 'threshold': 0.22},
] -%}
{% for fact in facts %}
_sob_{{ fact.name }}_unresolved as (
    select
        count(case when reason = 'not_in_tickers' then 1 end) as not_in_tickers,
        count(case when reason = 'outside_source_table' then 1 end) as outside_source_table,
        count(case when reason = 'outside_window' then 1 end) as outside_window
    from {{ source('raw', 'raw_sharadar_' ~ fact.name ~ '__unresolved') }}
),

_sob_{{ fact.name }}_total as (
    select count(*) as valid_rows
    from {{ source('raw', 'raw_sharadar_' ~ fact.name) }}
),

_sob_{{ fact.name }} as (
    select
        '{{ fact.name }}' as fact_table,
        cast({{ fact.threshold }} as double) as threshold,
        coalesce(t.valid_rows, 0) + coalesce(u.not_in_tickers, 0) + coalesce(u.outside_source_table, 0) + coalesce(u.outside_window, 0) as total_rows,
        coalesce(u.not_in_tickers, 0) as not_in_tickers,
        coalesce(u.outside_source_table, 0) as outside_source_table,
        coalesce(u.outside_window, 0) as outside_window
    from _sob_{{ fact.name }}_total t
    cross join _sob_{{ fact.name }}_unresolved u
),
{% endfor %}
_sob_breakdown as (
    {%- for fact in facts %}
    select
        fact_table,
        total_rows,
        not_in_tickers,
        outside_source_table,
        outside_window,
        case when total_rows > 0 then cast(not_in_tickers as double) / total_rows else 0.0 end as not_in_tickers_rate,
        threshold
    from _sob_{{ fact.name }}
    {%- if not loop.last %}
    union all
    {%- endif %}
    {%- endfor %}
)
{% endmacro %}
