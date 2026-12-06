with violations as (
    select
        date,
        security_id,
        period_end_date,
        known_from,
        metric_value,
        'known_from_in_future_relative_to_date' as failure_reason
    from {{ ref('__pit_test_fundamental') }}
    where known_from > date

    union all

    select
        date,
        security_id,
        period_end_date,
        known_from,
        metric_value,
        'future_revision_leaked_into_past' as failure_reason
    from {{ ref('__pit_test_fundamental') }}
    where security_id = 'S00000000000D002'
      and date in (date '2024-05-01', date '2024-07-01')
      and (metric_value != 200.0 or metric_value is null or known_from != date '2024-04-15')
)
select * from violations
