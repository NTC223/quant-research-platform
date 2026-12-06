{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_cm_session_calendar',
        tags=['layer::standardize', 'domain::common']
    )
}}

with seed_bounds as (
    select
        date '1990-01-01' as start_date,
        make_date(year(max(closed_date)), 12, 31) as end_date
    from {{ ref('seed_market_calendar') }}
),

calendar_spine as (
    select
        explode(sequence(start_date, end_date, interval 1 day)) as calendar_date
    from seed_bounds
),

nyse_closed as (
    select distinct closed_date
    from {{ ref('seed_market_calendar') }}
    where calendar = 'NYSE'
),

session_flagged as (
    select
        c.calendar_date,
        case
            when dayofweek(c.calendar_date) in (1, 7) then false
            when h.closed_date is not null then false
            else true
        end as is_session
    from calendar_spine c
    left join nyse_closed h
      on c.calendar_date = h.closed_date
)

select
    calendar_date,
    is_session
from session_flagged
