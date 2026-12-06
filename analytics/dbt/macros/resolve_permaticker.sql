{% macro resolve_permaticker(source_cte, source_tables) %}
{%- if source_tables is string -%}
    {%- set table_list = [source_tables] -%}
{%- else -%}
    {%- set table_list = source_tables -%}
{%- endif -%}
{%- if table_list | length == 1 -%}
_rpm_currency as (
    {{ sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table']) }}
      and _sl.source_table = '{{ table_list[0] }}'
),
{%- else -%}
_rpm_currency_all as (
    {{ sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table']) }}
      and _sl.source_table in ({% for t in table_list %}'{{ t }}'{% if not loop.last %}, {% endif %}{% endfor %})
),

_rpm_currency_ranked as (
    select
        permaticker,
        currency,
        row_number() over (
            partition by permaticker
            order by case source_table
                {% for t in table_list %}
                when '{{ t }}' then {{ loop.index }}
                {% endfor %}
                else 99
            end
        ) as _rpm_prio_rn
    from _rpm_currency_all
),

_rpm_currency as (
    select permaticker, currency
    from _rpm_currency_ranked
    where _rpm_prio_rn = 1
),
{%- endif -%}

_rpm_resolved as (
    select
        _rpm_src.*,
        _rpm_sec.security_id,
        _rpm_sec.cik,
        _rpm_c.currency as ticker_currency
    from {{ source_cte }} _rpm_src
    join {{ ref('std_pd_security_identifier') }} _rpm_id
      on _rpm_id.scheme = 'sharadar_permaticker'
     and _rpm_id.identifier_value = cast(_rpm_src.permaticker as string)
    join {{ ref('std_pd_security') }} _rpm_sec
      on _rpm_sec.security_id = _rpm_id.security_id
    left join _rpm_currency _rpm_c
      on _rpm_c.permaticker = _rpm_src.permaticker
)
{% endmacro %}
