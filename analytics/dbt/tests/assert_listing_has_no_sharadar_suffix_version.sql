with active_listing as (
    select
        security_id,
        symbol,
        row_number() over (
            partition by security_id
            order by case when valid_to is null then 0 else 1 end, valid_from desc
        ) as _rn
    from {{ ref('std_ar_listing') }}
),

security as (
    select
        s.security_id,
        l.symbol,
        s.last_price_date
    from {{ ref('std_pd_security') }} s
    join active_listing l
      on l.security_id = s.security_id
     and l._rn = 1
),

live_actions as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_actions')) }}
),

renamed as (
    select distinct s.security_id, s.symbol as suffixed_symbol
    from live_actions a
    join security s
      on s.symbol = a.ticker
    where a.action = 'tickerchangeto'
      and trim(a.contraticker) = s.symbol
      and s.symbol rlike '[0-9]$'
      and a.date >= s.last_price_date
),

listing as (
    select security_id, symbol, valid_from, valid_to
    from {{ ref('std_ar_listing') }}
)

select l.security_id, l.symbol, l.valid_from, l.valid_to
from listing l
join renamed r
  on r.security_id = l.security_id
 and r.suffixed_symbol = l.symbol
