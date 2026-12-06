{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ev_merger_acquisition',
        tags=['layer::standardize', 'domain::event']
    )
}}

with {{ sharadar_action_rows(['acquisitionby', 'mergerfrom']) }},

ma_src as (
    select
        security_id,
        date as event_date,
        coalesce(contra_name, contra_symbol) as counterparty_name,
        case action when 'acquisitionby' then 'acquired_by' else 'merged_from' end as event_type,
        contra_symbol as counterparty_symbol,
        run_date,
        mode,
        requested_at,
        landing_key
    from _sar_rows
    where coalesce(contra_name, contra_symbol) is not null
),

{{ bitemporal_version_chain(
    source_cte='ma_src',
    key_cols=['security_id', 'event_date', 'counterparty_name'],
    fingerprint_cols=['event_type', 'counterparty_symbol'],
    first_known_from_expr='event_date',
    publication=var('publication')['sharadar.actions']
) }}


select
    security_id,
    event_date,
    counterparty_name,
    event_type,
    counterparty_symbol,
    source_run_date,
    known_from,
    known_from_basis
from _bvc_versioned
