{% macro safe_div(num, den, mode='nonzero') %}
{%- if mode not in ['nonzero', 'positive', 'sign_aware'] -%}
    {{ exceptions.raise_compiler_error("safe_div: mode phải là 'nonzero'/'positive'/'sign_aware', nhận: " ~ mode) }}
{%- endif -%}
{%- set eps = '1e-9' -%}
{%- if mode == 'nonzero' -%}
    case when abs({{ den }}) >= {{ eps }} then ({{ num }}) / ({{ den }}) end
{%- else -%}
    case when ({{ den }}) >= {{ eps }} then ({{ num }}) / ({{ den }}) end
{%- endif -%}
{% endmacro %}
