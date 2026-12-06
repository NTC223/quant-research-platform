select count(*) as orphan_count
from {{ ref('std_ip_legal_entity_version') }} l
where l.sector_key is not null
  and not exists (select 1 from {{ ref('std_gr_sector') }} r where r.sector_key = l.sector_key)
having count(*) > 0
