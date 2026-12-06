{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_institutional_holding_summary',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_pr_institutional_holding_summary') }}
),

src_with_cik as (
    select
        s.*,
        sec.cik
    from src as s
    left join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.security_id
),

resolved as (
    select
        s.security_id,
        {{ listing_key_expr('_sec') }} as listing_key,
        {{ company_key_expr('_co') }} as company_key,
        s.quarter_end_date,
        s.share_holders,
        s.share_units,
        s.share_value,
        s.call_holders,
        s.call_units,
        s.call_value,
        s.put_holders,
        s.put_units,
        s.put_value,
        s.warrant_holders,
        s.warrant_units,
        s.warrant_value,
        s.debt_holders,
        s.debt_units,
        s.debt_value,
        s.preferred_holders,
        s.preferred_units,
        s.preferred_value,
        s.fund_holders,
        s.fund_units,
        s.fund_value,
        s.unidentified_holders,
        s.unidentified_units,
        s.unidentified_value,
        s.total_value,
        s.percent_of_total,
        s.known_from
    from src_with_cik as s
    {{ resolve_security_at('s', 'security_id', 'quarter_end_date') }}
    {{ resolve_company_at('s', 'cik', 'quarter_end_date') }}
)

select
    security_id,
    listing_key,
    company_key,
    quarter_end_date,
    share_holders,
    share_units,
    share_value,
    call_holders,
    call_units,
    call_value,
    put_holders,
    put_units,
    put_value,
    warrant_holders,
    warrant_units,
    warrant_value,
    debt_holders,
    debt_units,
    debt_value,
    preferred_holders,
    preferred_units,
    preferred_value,
    fund_holders,
    fund_units,
    fund_value,
    unidentified_holders,
    unidentified_units,
    unidentified_value,
    total_value,
    percent_of_total,
    known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['security_id', 'quarter_end_date']) }}
from resolved
