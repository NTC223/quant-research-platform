{% set lookback_rows = 0 %}
{% set lookback_sessions = 0 %}
{{
    config(
        materialized='incremental',
        full_refresh=false,
        incremental_strategy='insert_overwrite',
        partition_by=['months(date)'],
        on_schema_change='fail',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_date',
        tags=['layer::curated', 'engine_table'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=['prev_trading_day']
    )
}}

with calendar as (
    select
        calendar_date as date,
        next_trading_day
    from {{ next_trading_day() }}
    {% if is_incremental() %}
    where calendar_date >= {{ recompute_from() }}
    {% endif %}
),

trading as (
    select trade_date
    from {{ trading_days() }}
),

flagged as (
    select
        c.date,
        c.next_trading_day,
        t.trade_date is not null as is_trading_day,
        case when t.trade_date is not null then c.date end as self_if_trading
    from calendar c
    left join trading t on t.trade_date = c.date
),

{%- if is_incremental() %}
prev_state as (
    select max(prev_trading_day) as __state_prev
    from {{ this }}
    where date < {{ recompute_from() }}
),
{%- endif %}

final as (
    select
        f.date,
        f.is_trading_day,
        f.next_trading_day,
        {% if is_incremental() %}
        coalesce(
            max(f.self_if_trading) over (
                order by f.date
                rows between unbounded preceding and current row
            ),
            p.__state_prev
        ) as prev_trading_day,
        {% else %}
        max(f.self_if_trading) over (
            order by f.date
            rows between unbounded preceding and current row
        ) as prev_trading_day,
        {% endif %}
        current_timestamp as loaded_at,
        year(f.date) as year,
        quarter(f.date) as quarter,
        month(f.date) as month,
        case when dayofweek(f.date) = 1 then 7 else dayofweek(f.date) - 1 end as day_of_week,
        (f.date = last_day(f.date)) as is_month_end,
        (f.date = last_day(f.date) and month(f.date) in (3, 6, 9, 12)) as is_quarter_end
    from flagged f
    {% if is_incremental() %}
    cross join prev_state p
    {% endif %}
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
