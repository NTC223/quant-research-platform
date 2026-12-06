{% macro sharadar_first_seen() %}
select
    {{ sharadar_security_id('permaticker') }} as security_id,
    permaticker,
    min(valid_from_run) as first_seen_date
from {{ source('raw', 'raw_sharadar_tickers') }}
group by permaticker
{% endmacro %}
