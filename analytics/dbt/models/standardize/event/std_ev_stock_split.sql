{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ev_stock_split',
        tags=['layer::standardize', 'domain::event']
    )
}}

with {{ sharadar_action_rows(['split']) }},

splits_src as (
    select
        security_id,
        date as split_effective_date,
        cast(value as double) as numerator,
        cast(1 as double) as denominator,
        run_date,
        mode,
        requested_at,
        landing_key
    from _sar_rows
),

{{ bitemporal_version_chain(
    source_cte='splits_src',
    key_cols=['security_id', 'split_effective_date'],
    fingerprint_cols=['numerator', 'denominator'],
    first_known_from_expr='split_effective_date',
    publication=var('publication')['sharadar.actions']
) }}


select
    security_id,
    split_effective_date,
    numerator,
    denominator,
    source_run_date,
    known_from,
    known_from_basis
from _bvc_versioned
