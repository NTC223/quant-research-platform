{% macro collapse_asof(source_rel, key_cols, spine_rel, shape, max_staleness_days=none, period_col=none, exclude_cols=[]) %}

{%- if shape not in ['A', 'B'] -%}
    {{ exceptions.raise_compiler_error("collapse_asof: shape phải là 'A' hoặc 'B', nhận: " ~ shape) }}
{%- endif -%}
{%- if shape == 'B' and max_staleness_days is not none -%}
    {{ exceptions.raise_compiler_error("collapse_asof: shape B không nhận max_staleness_days -- khoảng [valid_from, valid_to) đã là ràng buộc còn-hiệu-lực") }}
{%- endif -%}
{%- if shape == 'A' and max_staleness_days is none -%}
    {{ exceptions.raise_compiler_error("collapse_asof: shape A bắt buộc truyền max_staleness_days -- không truyền sẽ forward-fill vô hạn (spec §2)") }}
{%- endif -%}

{%- set spine_keys = [] -%}
{%- set source_only_keys = [] -%}
{%- set value_cols = [] -%}
{%- if execute -%}
    {%- set spine_columns = adapter.get_columns_in_relation(spine_rel) | map(attribute='name') | list -%}
    {%- if spine_columns | length == 0 -%}
        {%- for k in key_cols -%}
            {%- do spine_keys.append(k) -%}
        {%- endfor -%}
    {%- else -%}
        {%- for k in key_cols -%}
            {%- if k in spine_columns -%}
                {%- do spine_keys.append(k) -%}
            {%- else -%}
                {%- do source_only_keys.append(k) -%}
            {%- endif -%}
        {%- endfor -%}
    {%- endif -%}
    {%- set src_columns = adapter.get_columns_in_relation(source_rel) -%}
    {%- for col in src_columns -%}
        {%- if col.name not in spine_keys -%}
            {%- do value_cols.append(col.name) -%}
        {%- endif -%}
    {%- endfor -%}
{%- endif -%}

with __collapse_ranked as (
    select
        s.date,
        {%- for k in spine_keys %}
        s.{{ k }},
        {%- endfor %}
        {%- for c in value_cols %}
        v.{{ c }},
        {%- endfor %}
        row_number() over (
            partition by s.date
                {%- for k in spine_keys %}, s.{{ k }}{% endfor %}
                {%- for k in source_only_keys %}, v.{{ k }}{% endfor %}
            order by
                {%- if period_col is not none %}
                v.{{ period_col }} desc,
                {%- endif %}
                v.known_from desc
        ) as __collapse_rn
    from {{ spine_rel }} s
    left join {{ source_rel }} v
        {%- set join_conditions = [] %}
        {%- for k in spine_keys %}
        {%- do join_conditions.append('v.' ~ k ~ ' = s.' ~ k) %}
        {%- endfor %}
        {%- do join_conditions.append('v.known_from <= s.date') %}
        {%- if shape == 'B' %}
        {%- do join_conditions.append('v.valid_from <= s.date') %}
        {%- do join_conditions.append('(v.valid_to is null or s.date < v.valid_to)') %}
        {%- endif %}
        {%- if max_staleness_days is not none %}
        {%- do join_conditions.append('s.date <= date_add(v.known_from, ' ~ max_staleness_days ~ ')') %}
        {%- endif %}
        on {{ join_conditions | join('
        and ') }}
)
select
    {%- set out_cols = [] -%}
    {%- if 'date' not in exclude_cols -%}
        {%- do out_cols.append('date') -%}
    {%- endif -%}
    {%- for k in spine_keys -%}
        {%- if k not in exclude_cols and k not in out_cols -%}
            {%- do out_cols.append(k) -%}
        {%- endif -%}
    {%- endfor -%}
    {%- for c in value_cols -%}
        {%- if c not in exclude_cols and c not in out_cols -%}
            {%- do out_cols.append(c) -%}
        {%- endif -%}
    {%- endfor -%}
    {%- for col in out_cols %}
    {{ col }}{% if not loop.last %},{% endif %}
    {%- endfor %}
from __collapse_ranked
where __collapse_rn = 1

{% endmacro %}
