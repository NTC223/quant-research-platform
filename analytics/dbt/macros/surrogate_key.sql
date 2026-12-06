{% macro surrogate_key(cols) %}
{%- if not cols -%}
    {{ exceptions.raise_compiler_error("surrogate_key: cols list must not be empty") }}
{%- endif -%}
{%- set conds = [] -%}
{%- for c in cols -%}
    {%- do conds.append(c ~ ' is not null') -%}
{%- endfor -%}
(case when {{ conds | join(' and ') }} then xxhash64({{ cols | join(', ') }}) end)
{%- endmacro %}
