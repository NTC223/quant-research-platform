select
    cik,
    count(*) as current_rows
from {{ ref('curated_dim_company') }}
where is_current
group by cik
having count(*) > 1
