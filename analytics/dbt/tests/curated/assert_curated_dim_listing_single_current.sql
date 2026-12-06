select
    security_id,
    count(*) as current_rows
from {{ ref('curated_dim_listing') }}
where is_current
group by security_id
having count(*) > 1
