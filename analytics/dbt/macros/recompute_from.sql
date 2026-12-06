{% macro recompute_from() %}
    {%- if not is_incremental() -%}
        {{ return(none) }}
    {%- endif -%}
    {%- set value = var('recompute_from', none) -%}
    {%- if value is none -%}
        {{ exceptions.raise_compiler_error("recompute_from: model incremental cần var recompute_from (python -m pipelines.modeling.build_inputs --print-vars)") }}
    {%- endif -%}
    {%- if not modules.re.match('^[0-9]{4}-[0-9]{2}-01$', value | string) -%}
        {{ exceptions.raise_compiler_error("recompute_from phải là YYYY-MM-01, nhận " ~ value) }}
    {%- endif -%}
    {{ return("date '" ~ value ~ "'") }}
{% endmacro %}
