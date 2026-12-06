with checked_cells as (
    select
        date,
        security_id,
        period_end_date,
        known_from,
        metric_value,
        'intermediate_date_must_pick_older_version' as failure_reason
    from {{ ref('__pit_test_fundamental') }}
    where security_id = 'S00000000000D001'
      and date = date '2024-05-01'
      and (known_from != date '2024-04-15' or metric_value != 100.0 or metric_value is null)

    union all

    select
        date,
        security_id,
        period_end_date,
        known_from,
        metric_value,
        'post_revision_date_must_pick_newer_version' as failure_reason
    from {{ ref('__pit_test_fundamental') }}
    where security_id = 'S00000000000D001'
      and date = date '2024-07-01'
      and (known_from != date '2024-06-15' or metric_value != 150.0 or metric_value is null)

    union all

    select
        date,
        security_id,
        period_end_date,
        known_from,
        metric_value,
        'two_tier_selection_regressed_to_old_period' as failure_reason
    from {{ ref('__pit_test_fundamental') }}
    where security_id = 'S00000000000D003'
      and date = date '2024-08-10'
      and (period_end_date != date '2024-06-30' or metric_value != 320.0 or metric_value is null)
)
select * from checked_cells
