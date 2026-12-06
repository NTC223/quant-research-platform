with fake_listing as (
    select 'SX' as security_id, 'AAA' as symbol,
           date '2015-01-01' as valid_from, date '2020-01-10' as valid_to
    union all
    select 'SX', 'BBB', date '2020-01-10', date '2022-06-01'
),

fake_events as (
    select 'SX' as security_id, date '2020-01-09' as event_date, 'AAA' as expected
    union all
    select 'SX', date '2020-01-10', 'BBB'
    union all
    select 'SX', date '2014-12-31', cast(null as string)
    union all
    select 'SX', date '2022-06-01', cast(null as string)
),

resolved_inline as (
    select
        e.security_id,
        e.event_date,
        e.expected,
        l.symbol as actual
    from fake_events e
    left join fake_listing l
      on l.security_id = e.security_id
     and e.event_date >= l.valid_from
     and (l.valid_to is null or e.event_date < l.valid_to)
),

probe as (
    select '__NO_SUCH_SECURITY__' as security_id, current_date as event_date
),

macro_rows as (
    select count(*) as n, max(_sec.symbol) as actual
    from probe
    {{ resolve_security_at('probe', 'security_id', 'event_date') }}
),

violations as (
    select security_id, event_date, expected, actual
    from resolved_inline
    where not (expected <=> actual)
    union all
    select '__NO_SUCH_SECURITY__', current_date, cast(null as string), actual
    from macro_rows
    where n <> 1 or actual is not null
)

select * from violations
