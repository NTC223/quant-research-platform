{% macro sharadar_security_id(permaticker_expr) %}
concat('S', upper(substr(sha2(concat('sharadar:', 'permaticker:', cast({{ permaticker_expr }} as string)), 256), 1, 15)))
{% endmacro %}

{% macro universe_category_and_sic(alias) %}
{%- set universe = var('universe', none) -%}
{%- if universe is none -%}
    {%- if execute -%}
        {{ exceptions.raise_compiler_error("Thiếu var `universe`. Chạy: VARS=$(python -m pipelines.modeling.universe_vars) rồi truyền --vars \"$VARS\" cho dbt.") }}
    {%- endif -%}
    false
{%- else -%}
(
    {{ alias }}.category in ({% for value in universe['category'] %}'{{ value }}'{% if not loop.last %}, {% endif %}{% endfor %})
    {%- if universe['excluded_siccodes'] %}
    and ({{ alias }}.siccode is null or {{ alias }}.siccode not in ({{ universe['excluded_siccodes'] | join(', ') }}))
    {%- endif %}
)
{%- endif -%}
{% endmacro %}

{% macro universe_rule(alias, max_run_date_expr) %}
{%- set universe = var('universe', none) -%}
{%- if universe is none -%}
    {%- if execute -%}
        {{ exceptions.raise_compiler_error("Thiếu var `universe`. Chạy: VARS=$(python -m pipelines.modeling.universe_vars) rồi truyền --vars \"$VARS\" cho dbt.") }}
    {%- endif -%}
    false
{%- else -%}
(
    {{ universe_category_and_sic(alias) }}
    and {{ alias }}.lastpricedate >= add_months({{ max_run_date_expr }}, -12 * {{ universe['window_years'] }})
)
{%- endif -%}
{% endmacro %}

{% macro sharadar_versions(relation) %}
    select _sv.*, _sv.valid_from_run as run_date, _sv.load_mode as mode
    from {{ relation }} _sv
{% endmacro %}

{% macro sharadar_current(relation) %}
    select _sc.*, _sc.valid_from_run as run_date, _sc.load_mode as mode
    from {{ relation }} _sc
    where _sc.valid_to_run is null
{% endmacro %}

{% macro sharadar_latest(relation, partition_cols) %}
    with _sl_ranked as (
        select
            _sl_raw.*,
            row_number() over (
                partition by {% for col in partition_cols %}_sl_raw.{{ col }}{% if not loop.last %}, {% endif %}{% endfor %}
                order by _sl_raw.valid_from_run desc
            ) as _sl_rn
        from {{ relation }} _sl_raw
    )
    select _sl.*, _sl.valid_from_run as run_date, _sl.load_mode as mode
    from _sl_ranked _sl
    where _sl._sl_rn = 1
{% endmacro %}

