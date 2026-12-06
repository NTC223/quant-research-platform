{% macro period_window_body(source_rel, key_col, axis_col, n, min_step_days=84, max_step_days=119) %}

with __src as (
    select * from {{ source_rel }}
),

__period_first_known as (
    select
        {{ key_col }},
        {{ axis_col }},
        min(known_from) as __first_known_from
    from __src
    group by {{ key_col }}, {{ axis_col }}
),

__anchor as (
    select distinct
        p.{{ key_col }},
        p.{{ axis_col }}          as __target_axis,
        v.known_from              as __as_of
    from __src p
    join __period_first_known pf
      on  pf.{{ key_col }} = p.{{ key_col }}
      and pf.{{ axis_col }} = p.{{ axis_col }}
    join __src v
      on  v.{{ key_col }} = p.{{ key_col }}
      and v.{{ axis_col }} <= p.{{ axis_col }}
      and v.known_from >= pf.__first_known_from
),

__resolved as (
    select
        a.__target_axis,
        a.__as_of,
        m.*,
        row_number() over (
            partition by a.{{ key_col }}, a.__target_axis, a.__as_of, m.{{ axis_col }}
            order by m.known_from desc
        ) as __ver_rn
    from __anchor a
    join __src m
      on  m.{{ key_col }} = a.{{ key_col }}
      and m.{{ axis_col }} <= a.__target_axis
      and m.known_from <= a.__as_of
),

__ranked as (
    select
        *,
        row_number() over (
            partition by {{ key_col }}, __target_axis, __as_of
            order by {{ axis_col }} desc
        ) - 1 as __rank
    from __resolved
    where __ver_rn = 1
),

__steps as (
    select
        *,
        datediff(
            {{ axis_col }},
            lead({{ axis_col }}) over (
                partition by {{ key_col }}, __target_axis, __as_of
                order by __rank
            )
        ) as __step
    from __ranked
),

__window_cut as (
    select
        *,
        coalesce(
            sum(
                case
                    when __step is not null and (__step < {{ min_step_days }} or __step > {{ max_step_days }})
                    then 1
                    else 0
                end
            ) over (
                partition by {{ key_col }}, __target_axis, __as_of
                order by __rank
                rows between unbounded preceding and 1 preceding
            ),
            0
        ) as __bad_prefix_sum
    from __steps
)

select *
from __window_cut
where __bad_prefix_sum = 0
  and __rank < {{ n }}

{% endmacro %}
