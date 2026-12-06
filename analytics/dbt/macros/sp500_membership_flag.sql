{% macro sp500_membership_flag(index_rel, sessions_cte, sp500_cfg=none, raw_sp500_rel=none) %}
{%- set sp500_cfg = sp500_cfg if sp500_cfg is not none else {} -%}
{%- set apply_floors = sp500_cfg.get('apply_floors', false) -%}
{%- set drop_assumed = sp500_cfg.get('drop_assumed_before_first_snapshot', true) -%}
{%- set candidates_only = sp500_cfg.get('candidates_only', true) -%}
{%- set raw_sp500_rel = raw_sp500_rel if raw_sp500_rel is not none else source('raw', 'raw_sharadar_sp500') -%}

{%- if apply_floors %}
    {{ exceptions.raise_compiler_error("sp500_membership_flag: apply_floors=true chưa hỗ trợ, cổng A hoãn (CTE " ~ sessions_cte ~ " không có is_eligible)") }}
{%- endif %}

{% if drop_assumed %}
first_sp500_snapshot as (
    select min(date) as first_snapshot_date
    from {{ raw_sp500_rel }}
    where action = 'historical'
),

sp500_intervals as (
    select
        i.security_id,
        case
            when i.known_from_basis = 'assumed_since_ipo' and snap.first_snapshot_date is not null
                then greatest(i.valid_from, snap.first_snapshot_date)
            else i.valid_from
        end as eff_valid_from,
        i.valid_to
    from {{ index_rel }} i
    cross join first_sp500_snapshot snap
    where i.index_symbol = 'SP500'
),
{% else %}
sp500_intervals as (
    select
        security_id,
        valid_from as eff_valid_from,
        valid_to
    from {{ index_rel }}
    where index_symbol = 'SP500'
),
{% endif %}

sp500_membership as (
    {%- if candidates_only %}
    select distinct
        s.date,
        s.security_id,
        true as in_topsp500
    from {{ sessions_cte }} s
    join sp500_intervals i
      on i.security_id = s.security_id
     and s.date >= i.eff_valid_from
     and (i.valid_to is null or s.date < i.valid_to)
    {%- else %}
    select distinct
        d.date,
        i.security_id,
        true as in_topsp500
    from (
        select distinct date from {{ sessions_cte }}
    ) d
    join sp500_intervals i
      on d.date >= i.eff_valid_from
     and (i.valid_to is null or d.date < i.valid_to)
    {%- endif %}
)
{% endmacro %}
