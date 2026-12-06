{% macro std_simple_model(
    source_table,
    resolve,
    key_cols,
    columns,
    known_from_expr,
    natural_key=none,
    where=none,
    first_known_from_basis_label='business_date',
    rewrite=none,
    publication=none,
    first_known_from_roll_calendar=none
) %}
{%- if publication is none -%}
    {%- set _raw_parts = source_table.replace('raw_', '', 1).split('_', 1) -%}
    {%- set _pub_key = _raw_parts[0] ~ '.' ~ _raw_parts[1] -%}
    {%- set publication = var('publication')[_pub_key] -%}
{%- endif -%}
{%- set _ssm_fingerprint = [] -%}
{%- for name in columns %}
{%- if name not in key_cols %}
{%- do _ssm_fingerprint.append(name) -%}
{%- endif %}
{%- endfor %}
with _ssm_live as (
    {{ sharadar_versions(source('raw', source_table)) }}
),

_ssm_src as (
    select *
    from _ssm_live
    {%- if rewrite %}
    {%- if is_incremental() %}
    where origin_date >= coalesce({{ rewrite_floor(rewrite[0], rewrite[1]) }}, date '0001-01-01')
    {%- if where %}
      and ({{ where }})
    {%- endif %}
    {%- elif where %}
    where {{ where }}
    {%- endif %}
    {%- elif where %}
    where {{ where }}
    {%- endif %}
),

{{ resolve_permaticker('_ssm_src', resolve) }},

_ssm_mapped as (
    select
        security_id,
        cik,
        {%- for name, expression in columns.items() %}
        {{ expression }} as {{ name }},
        {%- endfor %}
        run_date,
        mode,
        requested_at,
        landing_key
    from _rpm_resolved
),

{{ bitemporal_version_chain(
    source_cte='_ssm_mapped',
    key_cols=key_cols,
    fingerprint_cols=_ssm_fingerprint,
    first_known_from_expr=known_from_expr,
    publication=publication,
    first_known_from_basis_label=first_known_from_basis_label,
    first_known_from_roll_calendar=first_known_from_roll_calendar
) }}

select
    {%- for name in key_cols %}
    {{ name }},
    {%- endfor %}
    {%- for name in _ssm_fingerprint %}
    {{ name }},
    {%- endfor %}
    source_run_date,
    known_from,
    known_from_basis
from _bvc_versioned
{% endmacro %}

