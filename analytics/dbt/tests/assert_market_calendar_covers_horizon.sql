with session_bounds as (
    select
        'std_cm_session_calendar' as calendar_model,
        'NYSE' as calendar,
        min(calendar_date) as min_date,
        max(calendar_date) as max_date
    from {{ ref('std_cm_session_calendar') }}
),

publisher_bounds as (
    select
        'std_cm_publisher_calendar' as calendar_model,
        calendar,
        min(calendar_date) as min_date,
        max(calendar_date) as max_date
    from {{ ref('std_cm_publisher_calendar') }}
    group by calendar
),

all_bounds as (
    select * from session_bounds
    union all
    select * from publisher_bounds
),

violations as (
    select
        calendar_model,
        calendar,
        min_date,
        max_date,
        current_date() as today,
        date_add(current_date(), 365) as min_required_max
    from all_bounds
    where min_date > date '1990-01-02'
       or max_date < date_add(current_date(), 365)
)

select *
from violations
