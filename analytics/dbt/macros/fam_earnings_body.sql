{% macro fam_earnings_body(statement_rel) %}

with reported as (
    select security_id, period_end_date, known_from, eps_diluted_adj
    from {{ statement_rel }}
    where eps_diluted_adj is not null
),

windowed as (
    {{ period_window_body(
        source_rel='reported',
        key_col='security_id',
        axis_col='period_end_date',
        n=12
    ) }}
),

seasonal_diff as (
    select
        w.security_id,
        w.__target_axis,
        w.__as_of,
        w.__rank,
        w.eps_diluted_adj - lag4.eps_diluted_adj as __sdiff
    from windowed w
    left join windowed lag4
      on  lag4.security_id = w.security_id
      and lag4.__target_axis = w.__target_axis
      and lag4.__as_of = w.__as_of
      and lag4.__rank = w.__rank + 4
)

select
    security_id,
    __target_axis                                   as period_end_date,
    __as_of                                         as known_from,

    case when count(__sdiff) >= 8
         then {{ safe_div("max(case when __rank = 0 then __sdiff end)",
                          "stddev_samp(__sdiff)") }} end                          as standardized_unexpected_earnings

from seasonal_diff
group by security_id, __target_axis, __as_of

{% endmacro %}
