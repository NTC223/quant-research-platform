{{ config(severity='warn') }}

with any_tickers as (
    select distinct cast(t.permaticker as string) as permaticker
    from {{ source('raw', 'raw_sharadar_tickers') }} t
),

minted as (
    select security_id, identifier_value as permaticker
    from {{ ref('std_pd_security_identifier') }}
    where scheme = 'sharadar_permaticker'
)

select m.security_id, m.permaticker
from minted m
left anti join any_tickers a
  on a.permaticker = m.permaticker
