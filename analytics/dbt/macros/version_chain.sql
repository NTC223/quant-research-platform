{% macro version_chain(business_key_cols, known_from_col='known_from') %}
{%- if business_key_cols is string -%}
    {%- set business_key_cols = [business_key_cols] -%}
{%- endif -%}
{%- if not business_key_cols -%}
    {{ exceptions.raise_compiler_error("version_chain: business_key_cols list must not be empty") }}
{%- endif -%}
lead({{ known_from_col }}) over (partition by {{ business_key_cols | join(', ') }} order by {{ known_from_col }}) as known_to,
(lead({{ known_from_col }}) over (partition by {{ business_key_cols | join(', ') }} order by {{ known_from_col }}) is null) as is_current
{%- endmacro %}
