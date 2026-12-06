{% macro fam_group_body(listing_rel, spine_rel, security_rel, legal_entity_rel, sector_rel=ref('std_gr_sector'), industry_rel=ref('std_gr_industry')) %}

with listing_asof as (
    {{ collapse_asof(
        source_rel=listing_rel,
        key_cols=['security_id'],
        spine_rel=spine_rel,
        shape='B'
    ) }}
),

bridged as (
    select
        la.date,
        la.security_id,
        la.exchange_code,
        la.known_from as listing_known_from,
        sec.cik
    from listing_asof la
    join {{ security_rel }} sec on sec.security_id = la.security_id
),

entity_asof as (
    {{ collapse_asof(
        source_rel=legal_entity_rel,
        key_cols=['cik'],
        spine_rel='bridged',
        shape='B'
    ) }}
)

select
    b.date,
    b.security_id,
    sec.sector        as vendor_sector,
    ind.industry      as vendor_industry,
    cast('US' as string) as market,
    b.exchange_code   as exchange,
    e.country_code    as country,
    greatest(b.listing_known_from, e.known_from) as known_from,
    current_timestamp as loaded_at,
    e.fama_industry
from bridged b
left join entity_asof e on e.date = b.date and e.cik = b.cik
left join {{ sector_rel }} sec on sec.sector_key = e.sector_key
left join {{ industry_rel }} ind on ind.industry_key = e.industry_key

{% endmacro %}
