{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_company',
        tags=['layer::curated', 'star_table']
    )
}}

select
    {{ surrogate_key(['v.cik', 'v.valid_from']) }} as company_key,
    v.cik,
    v.company_name,
    v.sector_key,
    v.industry_key,
    v.sic_code,
    v.sic_sector,
    v.sic_industry,
    v.fama_industry,
    v.location,
    v.country_code,
    v.website,
    v.valid_from,
    v.valid_to,
    (v.valid_to is null) as is_current,
    v.known_from,
    current_timestamp as loaded_at
from {{ ref('std_ip_legal_entity_version') }} v
