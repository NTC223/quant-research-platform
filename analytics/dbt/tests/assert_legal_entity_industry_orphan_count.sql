select count(*) as orphan_count
from {{ ref('std_ip_legal_entity_version') }} l
where l.industry_key is not null
  and not exists (select 1 from {{ ref('std_gr_industry') }} r where r.industry_key = l.industry_key)
having count(*) > 0
