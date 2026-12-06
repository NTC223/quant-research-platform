{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ip_legal_entity_version',
        tags=['layer::standardize', 'domain::involved_party']
    )
}}

with tickers_snapshots_raw as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_tickers')) }}
),

permaticker_prio as (
    select
        permaticker,
        min(case source_table
            when 'SEP' then 1
            when 'SFP' then 2
            when 'SF3B' then 3
            when 'SF2' then 4
            when 'SF1' then 5
            else 6
        end) as best_prio
    from {{ source('raw', 'raw_sharadar_tickers') }}
    group by permaticker
),

tickers_snapshots as (
    select t.*
    from tickers_snapshots_raw t
    join permaticker_prio p
      on p.permaticker = t.permaticker
     and case t.source_table
            when 'SEP' then 1
            when 'SFP' then 2
            when 'SF3B' then 3
            when 'SF2' then 4
            when 'SF1' then 5
            else 6
         end = p.best_prio
),

with_security as (
    select
        s.cik,
        s.is_primary_class,
        s.first_price_date,
        t.*,
        min(case t.source_table
            when 'SEP' then 1
            when 'SFP' then 2
            when 'SF3B' then 3
            when 'SF2' then 4
            when 'SF1' then 5
            else 6
        end) over (partition by s.cik) as cik_best_table_prio
    from tickers_snapshots t
    join {{ ref('std_pd_security_identifier') }} i
      on i.scheme = 'sharadar_permaticker'
     and i.identifier_value = cast(t.permaticker as string)
    join {{ ref('std_pd_security') }} s
      on s.security_id = i.security_id
),

ranked_per_cik as (
    select
        *,
        row_number() over (
            partition by cik, run_date
            order by case when is_primary_class then 0 else 1 end, permaticker,
                     case mode when 'incremental' then 0 else 1 end, requested_at desc
        ) as rn,
        min(first_price_date) over (partition by cik) as cik_first_price_date
    from with_security
    where case source_table
            when 'SEP' then 1
            when 'SFP' then 2
            when 'SF3B' then 3
            when 'SF2' then 4
            when 'SF1' then 5
            else 6
          end = cik_best_table_prio
),

entity_src as (
    select
        r.cik,
        r.name as company_name,
        nullif(trim(r.sector), '') as sector,
        nullif(trim(r.industry), '') as industry,
        cast(r.siccode as string) as sic_code,
        nullif(trim(r.sicsector), '') as sic_sector,
        nullif(trim(r.sicindustry), '') as sic_industry,
        nullif(trim(r.famaindustry), '') as fama_industry,
        nullif(trim(r.location), '') as location,
        case
            when upper(trim(regexp_extract(location, '([^;]+)$', 1))) = 'U.S.A' then 'US'
            else c.country_code
        end as country_code,
        nullif(trim(r.companysite), '') as website,
        r.cik_first_price_date as first_price_date,
        r.run_date,
        r.requested_at,
        r.landing_key
    from ranked_per_cik r
    left join {{ ref('std_lo_country') }} c
      on lower(c.country_name) = lower(trim(regexp_extract(r.location, '([^;]+)$', 1)))
    where r.rn = 1
),

{{ bitemporal_version_chain(
    source_cte='entity_src',
    key_cols=['cik'],
    fingerprint_cols=['company_name', 'sector', 'industry', 'sic_code', 'sic_sector',
                      'sic_industry', 'fama_industry', 'location', 'country_code', 'website'],
    fingerprint_excluded_cols=['industry_key', 'sector_key'],
    first_known_from_expr='first_price_date',
    publication=var('publication')['sharadar.tickers'],
    first_known_from_basis_label='assumed_since_ipo',
    order_by='run_date desc'
) }},

versioned_intervals as (
    select
        cik,
        company_name,
        sector,
        industry,
        sic_code,
        sic_sector,
        sic_industry,
        fama_industry,
        location,
        country_code,
        website,
        case when prev_hash is null then coalesce(first_price_date, run_date) else run_date end as valid_from,
        lead(run_date) over (partition by cik order by run_date) as valid_to,
        source_run_date,
        known_from,
        known_from_basis
    from _bvc_versioned
)

select
    cik,
    company_name,
    upper(trim(sector)) as sector_key,
    upper(trim(industry)) as industry_key,
    sic_code,
    sic_sector,
    sic_industry,
    fama_industry,
    location,
    country_code,
    website,
    valid_from,
    valid_to,
    source_run_date,
    known_from,
    known_from_basis
from versioned_intervals
