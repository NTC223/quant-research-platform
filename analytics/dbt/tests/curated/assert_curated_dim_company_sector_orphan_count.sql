select count(*) as orphan_count
from {{ ref('curated_dim_company') }} c
where c.sector_key is not null
  and not exists (
      select 1 from {{ ref('curated_dim_sector') }} r where r.sector_key = c.sector_key
  )
having count(*) > 0
