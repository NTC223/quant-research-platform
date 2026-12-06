with snapshots as (
    select 'before' as snap, 229.57 as split_adj_open, 232.21 as split_adj_close, 232.21 as raw_close, 17048000.0 as volume
    union all
    select 'after', 459.14, 464.42, 232.21, 8524000.0
    union all
    select 'zero', 10.0, 0.0, 5.0, 100.0
    union all
    select 'null', 10.0, 5.0, cast(null as double), 100.0
),

converted as (
    select
        snap,
        {{ to_raw_basis('split_adj_open', 'per_share') }} as raw_open,
        {{ to_raw_basis('volume', 'share_count') }} as raw_volume,
        {{ to_raw_basis('split_adj_open', 'as_reported') }} as reported_open
    from snapshots
),

violations as (
    select snap, 'raw open must be 229.57' as problem
    from converted
    where snap in ('before', 'after') and not (raw_open <=> cast(229.57 as double))
    union all
    select snap, 'raw volume must be 17048000'
    from converted
    where snap in ('before', 'after') and not (raw_volume <=> cast(17048000 as double))
    union all
    select snap, 'a meaningless factor must give null'
    from converted
    where snap in ('zero', 'null') and (raw_open is not null or raw_volume is not null)
    union all
    select snap, 'as_reported must not touch the value'
    from converted
    where snap = 'after' and not (reported_open <=> cast(459.14 as double))
)

select * from violations
