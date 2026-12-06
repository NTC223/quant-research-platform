select a.index_symbol, a.security_id, a.valid_from, b.valid_from as other_valid_from
from {{ ref('std_ar_index_membership') }} a
join {{ ref('std_ar_index_membership') }} b
  on b.index_symbol = a.index_symbol
 and b.security_id = a.security_id
 and b.valid_from > a.valid_from
where a.valid_to is null
   or b.valid_from < a.valid_to
