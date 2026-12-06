select
    cik,
    count(*) as count_cik
from {{ ref('std_ip_legal_entity') }}
group by cik
having count(*) > 1 or cik is null
