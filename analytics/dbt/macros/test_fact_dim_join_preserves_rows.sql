{% test fact_dim_join_preserves_rows(model, key_column, dim_model, dim_key) %}
{%- if dim_model is string and not dim_model.startswith('ref(') -%}
    {%- set dim_relation = ref(dim_model) -%}
{%- elif dim_model is string and dim_model.startswith('ref(') -%}
    {%- set clean_name = dim_model.replace("ref('", "").replace("')", "").replace('ref("', '').replace('")', '') -%}
    {%- set dim_relation = ref(clean_name) -%}
{%- else -%}
    {%- set dim_relation = dim_model -%}
{%- endif -%}

with fact as (
    select count(*) as fact_count
    from {{ model }}
),

joined as (
    select count(*) as joined_count
    from {{ model }} f
    left join {{ dim_relation }} d
      on f.{{ key_column }} = d.{{ dim_key }}
)

select
    fact_count,
    joined_count
from fact
cross join joined
where fact_count != joined_count
{% endtest %}
