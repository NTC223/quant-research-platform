{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_pd_share_count_observation',
        tags=['layer::standardize', 'domain::product']
    )
}}

with {{ sharadar_fundamentals_rows(['ARQ'], with_split_factor=true) }},

share_src as (
    select
        security_id as reporting_security_id,
        cik,
        reportperiod as observation_date,
        date as filing_date,
        cast({{ to_raw_basis('sharesbas', 'share_count', 'filing_close', 'filing_closeunadj') }} as bigint) as outstanding_shares,
        cast(nullif(sharefactor, 0) as double) as share_factor,
        run_date,
        mode,
        requested_at,
        landing_key
    from _sfr_rows
),

{{ bitemporal_version_chain(
    source_cte='share_src',
    key_cols=['reporting_security_id', 'observation_date', 'filing_date'],
    fingerprint_cols=['outstanding_shares', 'share_factor'],
    fingerprint_excluded_cols=['cik'],
    first_known_from_expr='filing_date',
    publication=var('publication')['sharadar.fundamentals']
) }},


{{ drop_superseded_filing_versions(
    source_cte='_bvc_versioned',
    period_key_cols=['reporting_security_id', 'observation_date'],
    output_cte='live_versions'
) }},

collision_ranked as (
    select
        *,
        row_number() over (
            partition by reporting_security_id, observation_date, known_from
            order by filing_date desc, source_run_date desc
        ) as collision_rn
    from live_versions
),

deduped as (
    select * from collision_ranked where collision_rn = 1
)

select
    reporting_security_id,
    observation_date,
    filing_date,
    outstanding_shares,
    source_run_date,
    known_from,
    known_from_basis,
    share_factor
from deduped
