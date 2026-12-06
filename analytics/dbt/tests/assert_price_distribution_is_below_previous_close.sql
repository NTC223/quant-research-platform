{{ config(severity='warn') }}
with priced as (
    select
        security_id,
        date,
        total_distribution,
        lag(raw_close) over (partition by security_id order by date) / coalesce(split, 1.0) as prev_close_on_today_basis
    from {{ ref('__fam_price') }}
)

select security_id, date, total_distribution, prev_close_on_today_basis
from priced
where total_distribution > 0
  and total_distribution >= prev_close_on_today_basis
