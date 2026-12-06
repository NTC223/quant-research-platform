select count(*) as orphan_count
from {{ ref('curated_dim_company') }} c
where c.industry_key is not null
  and not exists (
      select 1 from {{ ref('curated_dim_industry') }} r where r.industry_key = c.industry_key
  )
having count(*) > 0
