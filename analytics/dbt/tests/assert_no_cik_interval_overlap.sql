with pairs as (
    select
        a.cik,
        a.valid_from as from_a,
        coalesce(a.valid_to, date '9999-12-31') as to_a,
        b.valid_from as from_b,
        coalesce(b.valid_to, date '9999-12-31') as to_b
    from {{ ref('std_ip_legal_entity_version') }} a
    join {{ ref('std_ip_legal_entity_version') }} b
      on a.cik = b.cik
     and (a.cik, a.valid_from) < (b.cik, b.valid_from)
)

select *
from pairs
where from_a < to_b and from_b < to_a
