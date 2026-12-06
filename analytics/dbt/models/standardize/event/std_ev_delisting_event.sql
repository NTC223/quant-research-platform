{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ev_delisting_event',
        tags=['layer::standardize', 'domain::event']
    )
}}

with {{ sharadar_action_rows(['delisted', 'regulatorydelisting', 'voluntarydelisting', 'bankruptcyliquidation']) }},

delistings_src as (
    select
        security_id,
        date as delisted_date,
        case
            when max(case when action = 'bankruptcyliquidation' then 1 else 0 end) = 1 then 'bankruptcy_liquidation'
            when max(case when action = 'regulatorydelisting' then 1 else 0 end) = 1 then 'regulatory'
            when max(case when action = 'voluntarydelisting' then 1 else 0 end) = 1 then 'voluntary'
            else 'unspecified'
        end as delisting_reason,
        cast(max(case when action = 'delisted' then value end) * 1000000 as decimal(28,4)) as vendor_market_cap,
        run_date,
        mode,
        max(requested_at) as requested_at,
        max(landing_key) as landing_key
    from _sar_rows
    group by security_id, date, run_date, mode
),

{{ bitemporal_version_chain(
    source_cte='delistings_src',
    key_cols=['security_id', 'delisted_date'],
    fingerprint_cols=['delisting_reason', 'vendor_market_cap'],
    first_known_from_expr='delisted_date',
    publication=var('publication')['sharadar.actions']
) }}


select
    security_id,
    delisted_date,
    delisting_reason,
    vendor_market_cap,
    source_run_date,
    known_from,
    known_from_basis
from _bvc_versioned
