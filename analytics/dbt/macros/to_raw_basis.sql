{% macro to_raw_basis(column, kind, close_col='split_adj_close', closeunadj_col='raw_close') %}
{%- if kind == 'as_reported' -%}
{{ column }}
{%- elif kind == 'per_share' -%}
case
    when {{ close_col }} is null or {{ closeunadj_col }} is null or {{ close_col }} = 0 or {{ closeunadj_col }} = 0 then null
    else round({{ column }} * {{ closeunadj_col }} / {{ close_col }}, 4)
end
{%- elif kind == 'share_count' -%}
case
    when {{ close_col }} is null or {{ closeunadj_col }} is null or {{ close_col }} = 0 or {{ closeunadj_col }} = 0 then null
    else round({{ column }} * {{ close_col }} / {{ closeunadj_col }}, 0)
end
{%- else -%}
{{ exceptions.raise_compiler_error("to_raw_basis: kind phải là 'per_share', 'share_count' hoặc 'as_reported', nhận " ~ kind) }}
{%- endif -%}
{% endmacro %}
