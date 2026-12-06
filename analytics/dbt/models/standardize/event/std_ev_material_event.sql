{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ev_material_event',
        tags=['layer::standardize', 'domain::event']
    )
}}

with events_live as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_events')) }}
),

events_src as (
    select *
    from events_live
    where ticker is not null
      and date is not null
      and eventcodes is not null
),

{{ resolve_permaticker('events_src', 'SEP') }},

exploded as (
    select
        r.cik,
        r.date as filing_date,
        cast(trim(c.code) as int) as event_code,
        r.run_date,
        r.mode,
        r.requested_at,
        r.landing_key
    from _rpm_resolved r
    lateral view explode(split(r.eventcodes, '[|]')) c as code
),

events_by_company as (
    select
        cik,
        filing_date,
        event_code,
        run_date,
        mode,
        max(requested_at) as requested_at,
        max(landing_key) as landing_key
    from exploded
    where event_code is not null
    group by cik, filing_date, event_code, run_date, mode
),

{{ bitemporal_version_chain(
    source_cte='events_by_company',
    key_cols=['cik', 'filing_date', 'event_code'],
    fingerprint_cols=['event_code'],
    first_known_from_expr='filing_date',
    publication=var('publication')['sharadar.events']
) }}


select
    cik,
    filing_date,
    event_code,
    source_run_date,
    known_from,
    known_from_basis
from _bvc_versioned
