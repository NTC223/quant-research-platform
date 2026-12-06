with landed as (
    select distinct series_id
    from {{ source('raw', 'raw_fred_series_observations') }}
)

select l.series_id
from landed l
left anti join {{ ref('std_cm_macro_series') }} s
  on s.series_id = l.series_id
