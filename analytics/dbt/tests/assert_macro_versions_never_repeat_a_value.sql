with ordered as (
    select
        series_id,
        observation_date,
        known_from,
        observation_value,
        lag(observation_value) over (
            partition by series_id, observation_date order by known_from
        ) as previous_value
    from {{ ref('std_cm_macro_observation') }}
)

select series_id, observation_date, known_from, observation_value
from ordered
where previous_value = observation_value
