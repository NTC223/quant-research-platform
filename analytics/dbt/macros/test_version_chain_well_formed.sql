{% test version_chain_well_formed(model, business_key=none, business_key_cols=none) %}
{%- set bk = business_key if business_key is not none else business_key_cols -%}
{%- if bk is none -%}
    {{ exceptions.raise_compiler_error("version_chain_well_formed requires business_key") }}
{%- endif -%}
{%- if bk is string -%}
    {%- set bk_cols = [bk] -%}
{%- else -%}
    {%- set bk_cols = bk -%}
{%- endif -%}
{%- set bk_expr = bk_cols | join(', ') -%}

with windowed as (
    select
        {{ bk_expr }},
        known_from,
        known_to,
        is_current,
        lead(known_from) over (partition by {{ bk_expr }} order by known_from) as expected_known_to,
        sum(case when is_current then 1 else 0 end) over (partition by {{ bk_expr }}) as current_count
    from {{ model }}
),

validation_errors as (
    select *
    from windowed
    where current_count != 1
       or is_current is null
       or (known_to is distinct from expected_known_to)
       or (is_current and known_to is not null)
       or (not is_current and known_to is null)
       or (known_to is not null and known_to <= known_from)
)

select *
from validation_errors
{% endtest %}
