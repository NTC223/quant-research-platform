with fred_runs as (
    select count(*) as load_count
    from {{ source('raw', 'raw_load_log') }}
    where source = 'fred'
      and endpoint = 'series_observations'
)

select load_count
from fred_runs
where load_count = 0
