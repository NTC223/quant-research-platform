with distinct_price_dates as (
    select trade_date
    from {{ trading_days() }}
),

price_bounds as (
    select
        min(trade_date) as min_trade_date,
        max(trade_date) as max_trade_date
    from distinct_price_dates
),

price_not_in_session as (
    select
        p.trade_date as violation_date,
        'trade_date in price bar is not a session' as reason
    from distinct_price_dates p
    left join {{ ref('std_cm_session_calendar') }} s
      on p.trade_date = s.calendar_date
    where s.is_session is distinct from true
),

session_not_in_price as (
    select
        s.calendar_date as violation_date,
        'session date missing from price bar' as reason
    from {{ ref('std_cm_session_calendar') }} s
    cross join price_bounds b
    left join distinct_price_dates p
      on s.calendar_date = p.trade_date
    where s.calendar_date between b.min_trade_date and b.max_trade_date
      and s.is_session = true
      and p.trade_date is null
),

violations as (
    select * from price_not_in_session
    union all
    select * from session_not_in_price
)

select *
from violations
