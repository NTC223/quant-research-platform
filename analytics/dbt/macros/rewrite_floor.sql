{% macro rewrite_floor(source_name, endpoint_name) %}
{%- set _planned = var('rewrite_floors', {}) -%}
{%- if source_name in _planned and endpoint_name in _planned[source_name] -%}
    {%- set _day = _planned[source_name][endpoint_name] | string -%}
    {%- if not modules.re.match('^[0-9]{4}-[0-9]{2}-01$', _day) -%}
        {{ exceptions.raise_compiler_error("rewrite_floors." ~ source_name ~ "." ~ endpoint_name ~ " phải là YYYY-MM-01, nhận " ~ _day) }}
    {%- endif -%}
    date '{{ _day }}'
{%- else -%}
{%- set windows = var('settle_window_days') -%}
{%- if source_name not in windows or endpoint_name not in windows[source_name] -%}
    {{ exceptions.raise_compiler_error("rewrite_floor: không có settle_window_days cho " ~ source_name ~ "." ~ endpoint_name) }}
{%- endif -%}
(
    select trunc(date_sub(max(_rf.run_date), {{ windows[source_name][endpoint_name] }}), 'MM')
    from {{ source('raw', 'raw_load_log') }} _rf
    where _rf.source = '{{ source_name }}'
      and _rf.endpoint = '{{ endpoint_name }}'
      and _rf.run_date < (
          select max(_rf2.run_date)
          from {{ source('raw', 'raw_load_log') }} _rf2
          where _rf2.source = '{{ source_name }}'
            and _rf2.endpoint = '{{ endpoint_name }}'
      )
)
{%- endif -%}
{% endmacro %}

