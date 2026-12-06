{% macro trading_days() %}
(
    select distinct p.trade_date
    from {{ ref('std_tx_daily_price_bar') }} p
    join {{ ref('std_pd_security') }} s
      on p.security_id = s.security_id
    where p.trade_date is not null
      and s.issuer_category like '%Stock%'
)
{% endmacro %}

{% macro next_trading_day() %}
(
    with _trading_days as (
        {{ trading_days() }}
    ),
    _bounds as (
        select min(trade_date) as first_day, max(trade_date) as last_day
        from _trading_days
    ),
    _calendar as (
        select explode(sequence(first_day, last_day, interval 1 day)) as calendar_date
        from _bounds
        where first_day is not null and last_day is not null
    ),
    _flagged as (
        select
            c.calendar_date,
            t.trade_date is not null as is_trading_day
        from _calendar c
        left join _trading_days t
          on c.calendar_date = t.trade_date
    )
    select
        calendar_date,
        min(case when is_trading_day then calendar_date end) over (
            order by calendar_date
            rows between current row and unbounded following
        ) as next_trading_day
    from _flagged
)
{% endmacro %}

{% macro next_business_day(publisher=none) %}
(
    select
        calendar,
        calendar_date,
        is_business_day,
        min(case when is_business_day then calendar_date end) over (
            partition by calendar
            order by calendar_date
            rows between 1 following and unbounded following
        ) as next_business_day
    from {{ ref('std_cm_publisher_calendar') }}
    {% if publisher is not none %}
    where calendar = '{{ publisher }}'
    {% endif %}
)
{% endmacro %}

{% macro prev_session() %}
(
    select
        calendar_date,
        is_session,
        max(case when is_session then calendar_date end) over (
            order by calendar_date
            rows between unbounded preceding and 1 preceding
        ) as prev_session
    from {{ ref('std_cm_session_calendar') }}
)
{% endmacro %}
