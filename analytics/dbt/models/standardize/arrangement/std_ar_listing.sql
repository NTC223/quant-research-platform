{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ar_listing',
        tags=['layer::standardize', 'domain::arrangement']
    )
}}

with securities as (
    select
        security_id,
        first_price_date,
        last_price_date,
        is_delisted
    from {{ ref('std_pd_security') }}
),

current_tickers_raw as (
    {{ sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table']) }}
),

prioritized_tickers as (
    select
        _lt.*,
        row_number() over (
            partition by _lt.permaticker
            order by case _lt.source_table
                when 'SEP' then 1
                when 'SFP' then 2
                when 'SF3B' then 3
                when 'SF2' then 4
                when 'SF1' then 5
                else 6
            end
        ) as _prio_rn
    from current_tickers_raw _lt
),

current_tickers as (
    select *
    from prioritized_tickers
    where _prio_rn = 1
),

first_seen as (
    {{ sharadar_first_seen() }}
),

sec as (
    select
        s.security_id,
        t.ticker as symbol,
        t.exchange,
        s.first_price_date,
        fs.first_seen_date,
        s.last_price_date,
        s.is_delisted,
        t.run_date as source_run_date
    from securities s
    join current_tickers t
      on s.security_id = {{ sharadar_security_id('t.permaticker') }}
    left join first_seen fs
      on fs.security_id = s.security_id
),

live_actions as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_actions')) }}
),

sharadar_renames as (
    select distinct
        s.security_id,
        a.date as event_date
    from live_actions a
    join sec s
      on s.symbol = a.ticker
    where a.action = 'tickerchangeto'
      and trim(a.contraticker) = s.symbol
      and s.symbol rlike '[0-9]$'
      and a.date >= s.last_price_date
),

change_events as (
    select distinct
        s.security_id,
        a.date as event_date,
        a.action,
        case when a.action in ('tickerchangefrom', 'tickerchangeto')
            then nullif(nullif(trim(a.contraticker), ''), 'N/A') end as symbol_value,
        case when a.action in ('exchangefrom', 'exchangeto')
            then nullif(nullif(trim(a.contraname), ''), 'N/A') end as exchange_value,
        (r.security_id is not null and a.action in ('tickerchangefrom', 'tickerchangeto')) as is_sharadar_rename
    from live_actions a
    join sec s
      on s.symbol = a.ticker
    left join sharadar_renames r
      on r.security_id = s.security_id
     and r.event_date = a.date
    where a.action in ('tickerchangefrom', 'tickerchangeto', 'exchangefrom', 'exchangeto')
      and (
          a.date <= coalesce(s.last_price_date, date '9999-12-31')
          or (r.security_id is not null and a.action in ('tickerchangefrom', 'tickerchangeto'))
      )
),

usable_events as (
    select *
    from change_events
    where symbol_value is not null or exchange_value is not null
),

initial_values as (
    select
        security_id,
        min_by(
            case when action = 'tickerchangefrom' then symbol_value end,
            case when action = 'tickerchangefrom' then event_date end
        ) as first_symbol,
        min_by(
            case when action = 'exchangefrom' then exchange_value end,
            case when action = 'exchangefrom' then event_date end
        ) as first_exchange
    from usable_events
    group by security_id
),

change_days as (
    select
        security_id,
        event_date,
        max(case when action = 'tickerchangeto' then symbol_value end) as symbol_to,
        max(case when action = 'exchangeto' then exchange_value end) as exchange_to
    from usable_events
    where not is_sharadar_rename
    group by security_id, event_date
),

points as (
    select
        s.security_id,
        coalesce(s.first_price_date, s.first_seen_date) as valid_from,
        0 as is_event,
        cast(null as string) as symbol_to,
        cast(null as string) as exchange_to,
        coalesce(s.first_price_date, s.first_seen_date) as order_date
    from sec s
    union all
    select
        c.security_id,
        greatest(c.event_date, coalesce(s.first_price_date, s.first_seen_date)) as valid_from,
        case when c.event_date > coalesce(s.first_price_date, s.first_seen_date) then 1 else 0 end as is_event,
        c.symbol_to,
        c.exchange_to,
        c.event_date as order_date
    from change_days c
    join sec s
      on s.security_id = c.security_id
),

carried as (
    select
        security_id,
        valid_from,
        is_event,
        order_date,
        last_value(symbol_to, true) over (
            partition by security_id order by order_date, is_event
            rows between unbounded preceding and current row
        ) as symbol_carried,
        last_value(exchange_to, true) over (
            partition by security_id order by order_date, is_event
            rows between unbounded preceding and current row
        ) as exchange_carried
    from points
),

collapsed as (
    select
        security_id,
        valid_from,
        max(is_event) as is_event,
        max_by(symbol_carried, order_date) as symbol_carried,
        max_by(exchange_carried, order_date) as exchange_carried
    from carried
    group by security_id, valid_from
),

versions as (
    select
        c.security_id,
        coalesce(c.symbol_carried, i.first_symbol, s.symbol) as symbol,
        coalesce(c.exchange_carried, i.first_exchange, nullif(s.exchange, 'INDEX')) as exchange_code,
        c.valid_from,
        c.is_event,
        lead(c.valid_from) over (partition by c.security_id order by c.valid_from) as next_valid_from,
        s.last_price_date,
        s.is_delisted,
        s.source_run_date
    from collapsed c
    join sec s
      on s.security_id = c.security_id
    left join initial_values i
      on i.security_id = c.security_id
),

{%- set publication = var('publication')['sharadar.actions'] -%}
{%- if publication.day_offset != 0 -%}
    {%- set _biz_target_date = "date_add(v.valid_from, " ~ publication.day_offset ~ ")" -%}
{%- else -%}
    {%- set _biz_target_date = "v.valid_from" -%}
{%- endif -%}

final as (
    select
        v.security_id,
        v.symbol,
        v.exchange_code,
        v.valid_from,
        coalesce(
            next_valid_from,
            case when is_delisted then date_add(last_price_date, 1) end
        ) as valid_to,
        v.source_run_date,
        {{ l2_known_from('cal', _biz_target_date, at_time_after_cutoff(publication.time_et)) }} as known_from,
        case when v.is_event = 1 then 'business_date' else 'assumed_since_ipo' end as known_from_basis
    from versions v
    left join {{ prev_session() }} cal
      on cal.calendar_date = {{ _biz_target_date }}
)

select
    security_id,
    symbol,
    exchange_code,
    valid_from,
    valid_to,
    source_run_date,
    known_from,
    known_from_basis
from final
