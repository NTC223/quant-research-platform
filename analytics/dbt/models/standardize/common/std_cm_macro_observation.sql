{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_cm_macro_observation',
        tags=['layer::standardize', 'domain::common']
    )
}}

with series as (
    select
        series_id,
        is_revisable,
        publication_lag_days,
        first_vintage_date,
        publication_calendar,
        publication_day_offset,
        publication_time_et
    from {{ ref('std_cm_macro_series') }}
),

fred_runs as (
    select
        case
            when l.requested_at_max is not null then {{ et_date('l.requested_at_max') }}
            else l.run_date
        end as log_date,
        case
            when l.requested_at_max is not null then {{ et_after_cutoff('l.requested_at_max') }}
            else true
        end as log_after_cutoff
    from {{ source('raw', 'raw_load_log') }} l
    where l.source = 'fred'
      and l.endpoint = 'series_observations'
),

fred_runs_kf as (
    select
        {{ l2_known_from('cal_log', 'r.log_date', 'r.log_after_cutoff') }} as kf_run
    from fred_runs r
    left join {{ prev_session() }} cal_log
      on cal_log.calendar_date = r.log_date
),

latest_run as (
    select max(kf_run) as max_known_from
    from fred_runs_kf
),

observations as (
    select
        series_id,
        date as observation_date,
        realtime_start,
        cast(value as double) as observation_value,
        valid_from_run as run_date
    from {{ source('raw', 'raw_fred_series_observations') }}
    where value is not null
      and value <> '.'
      and cast(value as double) is not null
),

with_previous as (
    select
        series_id,
        observation_date,
        realtime_start,
        observation_value,
        run_date,
        lag(observation_value) over (
            partition by series_id, observation_date order by realtime_start, run_date
        ) as previous_value
    from observations
),

versions as (
    select
        series_id,
        observation_date,
        realtime_start as vintage_date,
        observation_value,
        run_date,
        row_number() over (
            partition by series_id, observation_date order by realtime_start, run_date
        ) as version_number
    from with_previous
    where previous_value is null or previous_value <> observation_value
),

version_series as (
    select
        v.series_id,
        v.observation_date,
        v.vintage_date,
        v.observation_value,
        v.run_date,
        v.version_number,
        s.is_revisable,
        s.publication_lag_days,
        s.first_vintage_date,
        s.publication_calendar,
        s.publication_day_offset,
        s.publication_time_et
    from versions v
    join series s
      on s.series_id = v.series_id
    where s.is_revisable or v.version_number = 1
),

with_pub_date as (
    select
        vs.series_id,
        vs.observation_date,
        vs.vintage_date,
        vs.observation_value,
        vs.run_date,
        vs.version_number,
        vs.is_revisable,
        vs.publication_time_et,
        case
            when not vs.is_revisable then
                case
                    when vs.publication_day_offset = 0 and pub.is_business_day then vs.observation_date
                    else pub.next_business_day
                end
            else vs.vintage_date
        end as target_date,
        case
            when not vs.is_revisable then
                (vs.publication_time_et >= '09:00')
            when vs.version_number > 1 then
                true
            else
                (vs.publication_time_et >= '09:00')
        end as target_after_cutoff,
        case
            when vs.is_revisable
             and vs.version_number = 1
             and vs.observation_date < vs.first_vintage_date
             and vs.publication_lag_days is not null
            then date_add(vs.observation_date, cast(vs.publication_lag_days as int))
            else null
        end as assumed_date
    from version_series vs
    left join {{ next_business_day() }} pub
      on pub.calendar = vs.publication_calendar
     and pub.calendar_date = vs.observation_date
),

anchored as (
    select
        p.series_id,
        p.observation_date,
        p.vintage_date,
        p.observation_value,
        p.run_date,
        p.is_revisable,
        p.version_number,
        {{ l2_known_from('cal_target', 'p.target_date', 'p.target_after_cutoff') }} as kf_primary,
        case
            when p.assumed_date is not null then
                {{ l2_known_from('cal_assumed', 'p.assumed_date', 'p.publication_time_et >= \'09:00\'') }}
            else null
        end as kf_assumed
    from with_pub_date p
    left join {{ prev_session() }} cal_target
      on cal_target.calendar_date = p.target_date
    left join {{ prev_session() }} cal_assumed
      on cal_assumed.calendar_date = p.assumed_date
),

evaluated as (
    select
        series_id,
        observation_date,
        vintage_date,
        observation_value,
        run_date,
        is_revisable,
        kf_primary,
        kf_assumed,
        (kf_assumed is not null and kf_assumed < kf_primary) as assumed_date_active
    from anchored
),

rounded as (
    select
        series_id,
        observation_date,
        vintage_date,
        observation_value,
        run_date,
        case
            when assumed_date_active then kf_assumed
            else kf_primary
        end as known_from,
        case
            when not is_revisable then 'assumed_filing_lag'
            when assumed_date_active then 'assumed_filing_lag'
            else 'business_date'
        end as known_from_basis
    from evaluated
),

collision_ranked as (
    select
        series_id,
        observation_date,
        vintage_date,
        observation_value,
        run_date,
        known_from_basis,
        known_from,
        row_number() over (
            partition by series_id, observation_date, known_from
            order by vintage_date desc, run_date desc
        ) as collision_rn
    from rounded
),

collapsed as (
    select
        series_id,
        observation_date,
        vintage_date,
        observation_value,
        run_date,
        known_from_basis,
        known_from,
        lag(observation_value) over (partition by series_id, observation_date order by known_from) as previous_kept_value
    from collision_ranked
    where collision_rn = 1
)

select
    c.series_id,
    c.observation_date,
    c.observation_value,
    c.vintage_date,
    c.run_date as source_run_date,
    c.known_from,
    c.known_from_basis
from collapsed c
cross join latest_run r
where (c.previous_kept_value is null or c.previous_kept_value <> c.observation_value)
  and c.known_from <= r.max_known_from
