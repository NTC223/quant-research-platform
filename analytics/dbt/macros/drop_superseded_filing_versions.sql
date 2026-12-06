{% macro drop_superseded_filing_versions(source_cte, period_key_cols, output_cte) %}
_dsf_{{ output_cte }}_first as (
    select
        {{ period_key_cols | join(', ') }},
        filing_date,
        min(known_from) as first_known_from
    from {{ source_cte }}
    group by {{ period_key_cols | join(', ') }}, filing_date
),

_dsf_{{ output_cte }}_shadowed as (
    select distinct
        {%- for col in period_key_cols %}
        v.{{ col }},
        {%- endfor %}
        v.filing_date,
        v.known_from
    from {{ source_cte }} v
    join _dsf_{{ output_cte }}_first later
      on {%- for col in period_key_cols %}
         later.{{ col }} = v.{{ col }} and
         {%- endfor %}
         later.filing_date > v.filing_date
     and later.first_known_from <= v.known_from
),

{{ output_cte }} as (
    select v.*
    from {{ source_cte }} v
    left anti join _dsf_{{ output_cte }}_shadowed s
      on {%- for col in period_key_cols %}
         s.{{ col }} = v.{{ col }} and
         {%- endfor %}
         s.filing_date = v.filing_date
     and s.known_from = v.known_from
)
{% endmacro %}
