{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_cm_publisher_calendar',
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

calendars as (
    select distinct calendar
    from {{ ref('seed_market_calendar') }}
),

spine_by_calendar as (
    select
        k.calendar,
        c.calendar_date
    from calendar_spine c
    cross join calendars k
),

closures as (
    select distinct
        calendar,
        closed_date
    from {{ ref('seed_market_calendar') }}
),

business_day_flagged as (
    select
        s.calendar,
        s.calendar_date,
        case
            when dayofweek(s.calendar_date) in (1, 7) then false
            when c.closed_date is not null then false
            else true
        end as is_business_day
    from spine_by_calendar s
    left join closures c
      on s.calendar = c.calendar
     and s.calendar_date = c.closed_date
)

select
    calendar,
    calendar_date,
    is_business_day
from business_day_flagged
