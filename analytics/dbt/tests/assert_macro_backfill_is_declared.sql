with first_seen as (
    select
        series_id,
        date as observation_date,
        min(realtime_start) as first_realtime_start
    from {{ source('raw', 'raw_fred_series_observations') }}
    where value is not null and value <> '.'
    group by series_id, date
),

series_floor as (
    select series_id, min(first_realtime_start) as earliest_realtime_start
    from first_seen
    group by series_id
),

backfilled as (
    select
        f.series_id,
        s.earliest_realtime_start,
        count(*) as observations_sharing_it
    from first_seen f
    join series_floor s
      on s.series_id = f.series_id
     and s.earliest_realtime_start = f.first_realtime_start
    group by f.series_id, s.earliest_realtime_start
)

select
    b.series_id,
    b.earliest_realtime_start,
    b.observations_sharing_it,
    m.first_vintage_date
from backfilled b
join {{ ref('std_cm_macro_series') }} m
  on m.series_id = b.series_id
where m.is_revisable
  and (
      (b.observations_sharing_it > 1
          and (m.first_vintage_date is null or m.first_vintage_date <> b.earliest_realtime_start))
      or (b.observations_sharing_it = 1 and m.first_vintage_date is not null)
  )
