{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ev_spinoff',
        tags=['layer::standardize', 'domain::event']
    )
}}

with {{ sharadar_action_rows(['spinoff', 'spinoffdividend']) }},

spinoffs_src as (
    select
        security_id,
        date as spinoff_date,
        contra_symbol as spunoff_symbol,
        max(contra_name) as spunoff_name,
        max(case when action = 'spinoff' then value end) as spinoff_ratio,
        max(case when action = 'spinoffdividend' then value end) as spinoff_value_per_share,
        run_date,
        mode,
        max(requested_at) as requested_at,
        max(landing_key) as landing_key
    from _sar_rows
    where contra_symbol is not null
    group by security_id, date, contra_symbol, run_date, mode
),

{{ bitemporal_version_chain(
    source_cte='spinoffs_src',
    key_cols=['security_id', 'spinoff_date', 'spunoff_symbol'],
    fingerprint_cols=['spunoff_name', 'spinoff_ratio', 'spinoff_value_per_share'],
    first_known_from_expr='spinoff_date',
    publication=var('publication')['sharadar.actions']
) }}


select
    security_id,
    spinoff_date,
    spunoff_symbol,
    spunoff_name,
    spinoff_ratio,
    spinoff_value_per_share,
    source_run_date,
    known_from,
    known_from_basis
from _bvc_versioned
