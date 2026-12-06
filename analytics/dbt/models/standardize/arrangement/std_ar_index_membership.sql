{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ar_index_membership',
        tags=['layer::standardize', 'domain::arrangement']
    )
}}

with sp500_live as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_sp500')) }}
),

sp500_src as (
    select *
    from sp500_live
    where ticker is not null
      and date is not null
),

{{ resolve_permaticker('sp500_src', 'SEP') }},

rows_ranked as (
    select
        security_id,
        date as event_date,
        action,
        note,
        run_date,
        row_number() over (partition by security_id, date, action order by run_date desc, requested_at desc) as rn
    from _rpm_resolved
),

member_rows as (
    select security_id, event_date, action, note, run_date
    from rows_ranked
    where rn = 1
),


securities as (
    select security_id, first_price_date
    from {{ ref('std_pd_security') }}
),

loads as (
    select security_id, max(run_date) as source_run_date
    from member_rows
    group by security_id
),

events as (
    select security_id, event_date, action, note
    from member_rows
    where action in ('added', 'removed')
),

first_events as (
    select
        security_id,
        min(event_date) as first_event_date,
        min_by(action, event_date) as first_action
    from events
    group by security_id
),

snapshots as (
    select
        security_id,
        min(case when action = 'historical' then event_date end) as first_snapshot_date,
        max(case when action = 'historical' then event_date end) as last_snapshot_date,
        max(case when action = 'current' then 1 else 0 end) as in_current
    from member_rows
    where action in ('historical', 'current')
    group by security_id
),

assumed_openings as (
    select
        l.security_id,
        case
            when s.first_snapshot_date is not null
             and (f.first_event_date is null or s.first_snapshot_date < f.first_event_date)
                then s.first_snapshot_date
            else sec.first_price_date
        end as valid_from
    from loads l
    join securities sec
      on sec.security_id = l.security_id
    left join snapshots s
      on s.security_id = l.security_id
    left join first_events f
      on f.security_id = l.security_id
    where f.security_id is null or f.first_action = 'removed'
),

points as (
    select security_id, valid_from as point_date, 'open' as kind, 'assumed_since_ipo' as basis, cast(null as string) as note
    from assumed_openings
    union all
    select security_id, event_date as point_date, 'open' as kind, 'business_date' as basis, note
    from events
    where action = 'added'
    union all
    select security_id, event_date as point_date, 'close' as kind, cast(null as string) as basis, cast(null as string) as note
    from events
    where action = 'removed'
),

sequenced as (
    select
        security_id,
        point_date,
        kind,
        basis,
        note,
        lead(point_date) over (partition by security_id order by point_date, kind) as next_point_date
    from points
),

intervals as (
    select
        q.security_id,
        q.point_date as valid_from,
        coalesce(
            q.next_point_date,
            case
                when coalesce(s.in_current, 0) = 1 then cast(null as date)
                when s.last_snapshot_date >= q.point_date then date_add(s.last_snapshot_date, 1)
            end
        ) as valid_to,
        q.basis as known_from_basis,
        q.note
    from sequenced q
    left join snapshots s
      on s.security_id = q.security_id
    where q.kind = 'open'
),

{%- set publication = var('publication')['sharadar.sp500'] -%}
{%- if publication.day_offset != 0 -%}
    {%- set _biz_target_date = "date_add(i.valid_from, " ~ publication.day_offset ~ ")" -%}
{%- else -%}
    {%- set _biz_target_date = "i.valid_from" -%}
{%- endif -%}

final as (
    select
        'SP500' as index_symbol,
        i.security_id,
        i.valid_from,
        i.valid_to,
        to_date(nullif(regexp_extract(i.note, 'Announced ([0-9]{4}-[0-9]{2}-[0-9]{2})', 1), '')) as announced_date,
        l.source_run_date,
        {{ l2_known_from('cal', _biz_target_date, at_time_after_cutoff(publication.time_et)) }} as known_from,
        i.known_from_basis
    from intervals i
    join loads l
      on l.security_id = i.security_id
    left join {{ prev_session() }} cal
      on cal.calendar_date = {{ _biz_target_date }}
    where i.valid_to is null or i.valid_to > i.valid_from
)

select
    index_symbol,
    security_id,
    valid_from,
    valid_to,
    announced_date,
    source_run_date,
    known_from,
    known_from_basis
from final
