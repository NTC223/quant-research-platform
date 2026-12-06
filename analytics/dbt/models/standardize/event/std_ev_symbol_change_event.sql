{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ev_symbol_change_event',
        tags=['layer::standardize', 'domain::event']
    )
}}

with {{ sharadar_action_rows(['tickerchangefrom', 'tickerchangeto']) }},

active_listings as (
    select
        security_id,
        symbol,
        row_number() over (
            partition by security_id
            order by case when valid_to is null then 0 else 1 end, valid_from desc
        ) as _rn
    from {{ ref('std_ar_listing') }}
),

securities as (
    select
        s.security_id,
        l.symbol,
        s.last_price_date
    from {{ ref('std_pd_security') }} s
    join active_listings l
      on l.security_id = s.security_id
     and l._rn = 1
),

sharadar_renames as (
    select distinct
        r.security_id,
        r.date as change_date
    from _sar_rows r
    join securities s
      on s.security_id = r.security_id
    where r.action = 'tickerchangeto'
      and r.contra_symbol = s.symbol
      and s.symbol rlike '[0-9]$'
      and r.date >= s.last_price_date
),

paired as (
    select
        r.security_id,
        r.date as change_date,
        max(case when r.action = 'tickerchangefrom' then r.contra_symbol end) as old_symbol,
        max(case when r.action = 'tickerchangeto' then r.contra_symbol end) as new_symbol,
        r.run_date,
        r.mode,
        max(r.requested_at) as requested_at,
        max(r.landing_key) as landing_key
    from _sar_rows r
    left anti join sharadar_renames x
      on x.security_id = r.security_id
     and x.change_date = r.date
    group by r.security_id, r.date, r.run_date, r.mode
),

changes_src as (
    select *
    from paired
    where old_symbol is not null
      and new_symbol is not null
),

{{ bitemporal_version_chain(
    source_cte='changes_src',
    key_cols=['security_id', 'change_date'],
    fingerprint_cols=['old_symbol', 'new_symbol'],
    first_known_from_expr='change_date',
    publication=var('publication')['sharadar.actions']
) }}


select
    security_id,
    change_date,
    old_symbol,
    new_symbol,
    source_run_date,
    known_from,
    known_from_basis
from _bvc_versioned
