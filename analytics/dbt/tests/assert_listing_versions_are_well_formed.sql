with listing as (
    select * from {{ ref('std_ar_listing') }}
),

security as (
    select security_id, first_price_date, last_price_date, is_delisted from {{ ref('std_pd_security') }}
),

first_seen as (
    {{ sharadar_first_seen() }}
),

bad_interval as (
    select security_id, 'empty_or_negative_interval' as problem
    from listing
    where valid_to is not null and valid_to <= valid_from
),

per_security as (
    select
        s.security_id,
        s.is_delisted,
        s.last_price_date,
        sum(case when l.valid_from = coalesce(s.first_price_date, fs.first_seen_date) then 1 else 0 end) as first_versions,
        sum(case when l.valid_to is null and l.security_id is not null then 1 else 0 end) as open_versions
    from security s
    left join first_seen fs
      on fs.security_id = s.security_id
    left join listing l
      on l.security_id = s.security_id
    group by s.security_id, s.is_delisted, s.last_price_date
),

bad_first as (
    select security_id, 'not_exactly_one_first_version' as problem
    from per_security
    where first_versions <> 1
),

bad_open as (
    select security_id, 'wrong_number_of_open_versions' as problem
    from per_security
    where open_versions <> case when is_delisted = true and last_price_date is not null then 0 else 1 end
)

select * from bad_interval
union all
select * from bad_first
union all
select * from bad_open
