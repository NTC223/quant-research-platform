{% macro bitemporal_version_chain(
    source_cte,
    key_cols,
    fingerprint_cols,
    first_known_from_expr,
    publication,
    fingerprint_excluded_cols=[],
    first_known_from_is_system_time=false,
    first_known_from_basis_label='business_date',
    order_by='run_date desc, landing_key desc',
    first_known_from_roll_calendar=none
) %}
{%- if publication is none or publication.day_offset is not defined or publication.time_et is not defined -%}
    {{ exceptions.raise_compiler_error("bitemporal_version_chain: publication dict with day_offset and time_et is required") }}
{%- endif -%}

_bvc_ranked as (
    select
        *,
        row_number() over (
            partition by {{ key_cols | join(', ') }}, run_date
            order by {{ order_by }}
        ) as _bvc_rn
    from {{ source_cte }}
),

_bvc_latest as (
    select * from _bvc_ranked where _bvc_rn = 1
),

_bvc_fingerprinted as (
    select
        *,
        {{ attr_fingerprint(fingerprint_cols) }} as attr_hash
    from _bvc_latest
),

_bvc_with_previous as (
    select
        *,
        lag(attr_hash) over (
            partition by {{ key_cols | join(', ') }}
            order by run_date
        ) as prev_hash
    from _bvc_fingerprinted
),

_bvc_change_points as (
    select *
    from _bvc_with_previous
    where prev_hash is null or attr_hash != prev_hash
),

_bvc_dates as (
    select
        c.*,
        case
            when c.requested_at is not null then {{ et_date('c.requested_at') }}
            else c.run_date
        end as _bvc_pull_date,
        case
            when c.requested_at is not null then {{ et_after_cutoff('c.requested_at') }}
            else true
        end as _bvc_pull_after_cutoff
{%- if not first_known_from_is_system_time %}
    {%- if first_known_from_roll_calendar %},
        case
            when pub_cal.is_business_day then ({{ first_known_from_expr }})
            else pub_cal.next_business_day
        end as _bvc_rolled_biz_date
    {%- else %},
        ({{ first_known_from_expr }}) as _bvc_rolled_biz_date
    {%- endif %}
{%- endif %}
    from _bvc_change_points c
{%- if not first_known_from_is_system_time and first_known_from_roll_calendar %}
    left join {{ next_business_day(first_known_from_roll_calendar) }} pub_cal
      on pub_cal.calendar = '{{ first_known_from_roll_calendar }}'
     and pub_cal.calendar_date = ({{ first_known_from_expr }})
{%- endif %}
),

_bvc_with_raw_known_from as (
{%- if not first_known_from_is_system_time %}
    {%- if publication.day_offset != 0 %}
        {%- set _biz_target_date = "date_add(r._bvc_rolled_biz_date, " ~ publication.day_offset ~ ")" -%}
    {%- else %}
        {%- set _biz_target_date = "r._bvc_rolled_biz_date" -%}
    {%- endif %}
{%- endif %}
    select
        r.*,
        r.run_date as source_run_date,
        r.requested_at as source_requested_at,
        {{ l2_known_from('cal_pull', 'r._bvc_pull_date', 'r._bvc_pull_after_cutoff') }} as _bvc_kf_pull
{%- if not first_known_from_is_system_time %},
        {{ l2_known_from('cal_biz', _biz_target_date, at_time_after_cutoff(publication.time_et)) }} as _bvc_kf_business
{%- endif %}
    from _bvc_dates r
    left join {{ prev_session() }} cal_pull
      on cal_pull.calendar_date = r._bvc_pull_date
{%- if not first_known_from_is_system_time %}
    left join {{ prev_session() }} cal_biz
      on cal_biz.calendar_date = {{ _biz_target_date }}
{%- endif %}
),

_bvc_computed as (
    select
        r.*,
{%- if first_known_from_is_system_time %}
        r._bvc_kf_pull as known_from,
{%- else %}
        case
            when r.prev_hash is null then least(r._bvc_kf_business, r._bvc_kf_pull)
            else r._bvc_kf_pull
        end as known_from,
{%- endif %}
{% if first_known_from_is_system_time %}
        'system_time' as known_from_basis
{% else %}
        case
            when r.prev_hash is null and r._bvc_kf_business <= r._bvc_kf_pull
                then '{{ first_known_from_basis_label }}'
            else 'system_time'
        end as known_from_basis
{% endif %}
    from _bvc_with_raw_known_from r
),

_bvc_collision_ranked as (
    select
        *,
        row_number() over (
            partition by {{ key_cols | join(', ') }}, known_from
            order by requested_at desc nulls last, source_run_date desc, landing_key desc
        ) as _bvc_collision_rn
    from _bvc_computed
),

_bvc_versioned as (
    select * from _bvc_collision_ranked where _bvc_collision_rn = 1
)
{% endmacro %}
