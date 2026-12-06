with price_horizon as (
    select max(last_price_date) as max_last_price_date
    from {{ ref('std_pd_security') }}
)
select m.index_symbol, m.security_id, m.valid_from
from {{ ref('std_ar_index_membership') }} m
join {{ ref('std_pd_security') }} s
  on s.security_id = m.security_id
cross join price_horizon h
where m.valid_to is null
  and s.is_delisted
  and s.last_price_date < date_sub(h.max_last_price_date, 10)
