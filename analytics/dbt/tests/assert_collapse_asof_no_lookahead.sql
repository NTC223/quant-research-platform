{% set collapsed_models = ['__fam_fundamental', '__fam_ttm', '__fam_earnings', '__fam_group'] %}

{% for m in collapsed_models %}
{% if not loop.first %}union all{% endif %}
select '{{ m }}' as model, date, security_id, known_from
from {{ ref(m) }}
where known_from > date
{% endfor %}
