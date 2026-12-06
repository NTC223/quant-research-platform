with pairs as (
    select
        a.security_id,
        a.valid_from as from_a,
        coalesce(a.valid_to, date '9999-12-31') as to_a,
        b.valid_from as from_b,
        coalesce(b.valid_to, date '9999-12-31') as to_b
    from {{ ref('std_ar_listing') }} a
    join {{ ref('std_ar_listing') }} b
      on a.security_id = b.security_id
     and a.valid_from < b.valid_from
)

select *
from pairs
where from_a < to_b and from_b < to_a
