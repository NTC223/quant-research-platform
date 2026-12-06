{{
    config(
        severity = 'error'
    )
}}

with ttm_windowed as (
    {{ period_window_body(
        source_rel=ref('__fam_statement_periodic'),
        key_col='security_id',
        axis_col='period_end_date',
        n=5,
        min_step_days=0,
        max_step_days=1000000
    ) }}
),

ttm_step_summary as (
    select
        security_id,
        __target_axis as period_end_date,
        __as_of       as known_from,
        max(case when __rank in (0, 1, 2) and (__step < 84 or __step > 119) then 1 else 0 end) as has_bad_step_ttm,
        max(case when __rank in (0, 1, 2, 3) and (__step < 84 or __step > 119) then 1 else 0 end) as has_bad_step_avg
    from ttm_windowed
    group by security_id, __target_axis, __as_of
),

ttm_violations as (
    select
        'ttm' as check_type,
        t.security_id,
        t.period_end_date,
        t.known_from,
        case
            when t.revenue_ttm is not null and s.has_bad_step_ttm = 1 and t.avg_total_assets is not null and s.has_bad_step_avg = 1
                then 'revenue_ttm and avg_total_assets non-null with non-contiguous quarters'
            when t.revenue_ttm is not null and s.has_bad_step_ttm = 1
                then 'revenue_ttm non-null with non-contiguous quarters'
            else 'avg_total_assets non-null with non-contiguous quarters'
        end as violation_reason
    from {{ ref('__fam_ttm_periodic') }} t
    join ttm_step_summary s
      on  s.security_id = t.security_id
      and s.period_end_date = t.period_end_date
      and s.known_from = t.known_from
    where (t.revenue_ttm is not null and s.has_bad_step_ttm = 1)
       or (t.avg_total_assets is not null and s.has_bad_step_avg = 1)
),

sue_reported as (
    select
        security_id,
        period_end_date,
        known_from,
        eps_diluted_adj
    from {{ ref('__fam_statement_periodic') }}
    where eps_diluted_adj is not null
),

sue_windowed as (
    {{ period_window_body(
        source_rel='sue_reported',
        key_col='security_id',
        axis_col='period_end_date',
        n=12,
        min_step_days=0,
        max_step_days=1000000
    ) }}
),

sue_step_summary as (
    select
        security_id,
        __target_axis as period_end_date,
        __as_of       as known_from,
        max(case when __rank between 0 and 10 and (__step < 84 or __step > 119) then 1 else 0 end) as has_bad_step_sue
    from sue_windowed
    group by security_id, __target_axis, __as_of
),

sue_violations as (
    select
        'sue' as check_type,
        e.security_id,
        e.period_end_date,
        e.known_from,
        'standardized_unexpected_earnings non-null with non-contiguous quarters' as violation_reason
    from {{ ref('__fam_earnings_periodic') }} e
    join sue_step_summary s
      on  s.security_id = e.security_id
      and s.period_end_date = e.period_end_date
      and s.known_from = e.known_from
    where e.standardized_unexpected_earnings is not null
      and s.has_bad_step_sue = 1
)

select
    check_type,
    security_id,
    period_end_date,
    known_from,
    violation_reason
from ttm_violations

union all

select
    check_type,
    security_id,
    period_end_date,
    known_from,
    violation_reason
from sue_violations
