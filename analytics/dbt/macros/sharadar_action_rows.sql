{% macro sharadar_action_rows(actions) %}
_sar_live as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_actions')) }}
),

_sar_src as (
    select
        permaticker,
        ticker,
        date,
        action,
        name,
        value,
        nullif(nullif(trim(contraticker), ''), 'N/A') as contra_symbol,
        nullif(nullif(trim(contraname), ''), 'N/A') as contra_name,
        run_date,
        mode,
        requested_at,
        landing_key
    from _sar_live
    where action in ({% for value in actions %}'{{ value }}'{% if not loop.last %}, {% endif %}{% endfor %})
      and ticker is not null
      and date is not null
),

{{ resolve_permaticker('_sar_src', ['SEP', 'SFP', 'SF3B', 'SF2', 'SF1']) }},

_sar_rows as (
    select *
    from _rpm_resolved
)
{% endmacro %}

