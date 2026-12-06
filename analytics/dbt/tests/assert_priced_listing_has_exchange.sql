with listing as (
    select * from {{ ref('std_ar_listing') }}
),

security as (
    select security_id, first_price_date, issuer_category from {{ ref('std_pd_security') }}
),

priced_null_exchange as (
    select
        l.security_id,
        l.valid_from,
        l.symbol,
        l.exchange_code,
        s.first_price_date
    from listing l
    join security s
      on s.security_id = l.security_id
    where l.exchange_code is null
      and s.first_price_date is not null
      and s.issuer_category <> 'IDX'
)

select *
from priced_null_exchange
