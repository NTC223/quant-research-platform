{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_share_count',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select
        s.reporting_security_id,
        s.observation_date,
        s.filing_date,
        s.outstanding_shares,
        s.share_factor,
        s.known_from,
        sec.cik
    from {{ ref('std_pd_share_count_observation') }} as s
    join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.reporting_security_id
)

select
    s.reporting_security_id,
    s.observation_date,
    s.filing_date,
    s.outstanding_shares,
    s.known_from,
    s.share_factor,
    {{ company_key_expr() }} as company_key,
    current_timestamp as loaded_at,
    {{ version_chain(['s.reporting_security_id', 's.observation_date'], known_from_col='s.known_from') }}
from src as s
{{ resolve_company_at('s', 'cik', 'observation_date') }}
