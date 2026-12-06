{% set lookback_rows = 1 %}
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
        alias='__fam_benchmark',
        tags=['layer::curated', 'internal'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=[]
    )
}}

with benchmark_security as (
    select distinct id.security_id
    from {{ source('raw', 'raw_sharadar_funds') }} f
    join {{ ref('std_pd_security_identifier') }} id
      on id.scheme = 'sharadar_permaticker'
     and id.identifier_value = cast(f.permaticker as string)
    where f.ticker = '{{ var("benchmark") }}'
),

bars_versioned as (
    select
        p.trade_date as date,
        p.raw_close,
        row_number() over (
            partition by p.trade_date
            order by p.known_from desc, p.source_run_date desc
        ) as __bar_rn
    from {{ ref('std_tx_daily_price_bar') }} p
    join benchmark_security b
      on p.security_id = b.security_id
),

bars as (
    select date, raw_close
    from bars_versioned
    where __bar_rn = 1
),

{% if is_incremental() %}
bars_before_ranked as (
    select b.*,
           row_number() over (order by b.date desc) as __lookback_rn
    from bars b
    where b.date < {{ recompute_from() }}
),

bars_read as (
    select date, raw_close
    from bars
    where date >= {{ recompute_from() }}
    union all
    select date, raw_close
    from bars_before_ranked
    where __lookback_rn <= {{ lookback_rows }}
),
{% else %}
bars_read as (
    select date, raw_close
    from bars
),
{% endif %}

bars_ranked as (
    select
        date,
        raw_close,
        lag(raw_close) over (order by date) as prev_raw_close
    from bars_read
),

split_versioned as (
    select
        s.split_effective_date as event_date,
        s.numerator,
        s.denominator,
        row_number() over (
            partition by s.split_effective_date
            order by s.known_from desc, s.source_run_date desc
        ) as __split_rn
    from {{ ref('std_ev_stock_split') }} s
    join benchmark_security b
      on s.security_id = b.security_id
),

split_latest as (
    select event_date, numerator, denominator
    from split_versioned
    where __split_rn = 1
),

split_snapped as (
    select
        coalesce(n.next_trading_day, s.event_date) as ex_date,
        s.numerator,
        s.denominator
    from split_latest s
    left join {{ next_trading_day() }} n
        on  n.calendar_date = s.event_date
        and datediff(n.next_trading_day, s.event_date) <= 7
    where s.numerator > 0 and s.denominator > 0
),

split_factor as (
    select
        ex_date,
        exp(sum(ln(cast(denominator as double) / cast(numerator as double)))) as price_factor
    from split_snapped
    group by ex_date
),

dividend_versioned as (
    select
        d.ex_dividend_date as event_date,
        d.dividend,
        row_number() over (
            partition by d.ex_dividend_date
            order by d.known_from desc, d.source_run_date desc
        ) as __dividend_rn
    from {{ ref('std_ev_cash_dividend') }} d
    join benchmark_security b
      on d.security_id = b.security_id
),

dividend_latest as (
    select event_date, dividend
    from dividend_versioned
    where __dividend_rn = 1
),

dividend_snapped as (
    select
        coalesce(n.next_trading_day, d.event_date) as ex_date,
        d.dividend
    from dividend_latest d
    left join {{ next_trading_day() }} n
        on  n.calendar_date = d.event_date
        and datediff(n.next_trading_day, d.event_date) <= 7
),

dividend_factor as (
    select
        ex_date,
        sum(dividend) as cash_dividend
    from dividend_snapped
    group by ex_date
),

returns_calc as (
    select
        b.date,
        case
            when b.prev_raw_close is null or b.prev_raw_close = 0 or coalesce(s.price_factor, 1.0) = 0
            then null
            else (b.raw_close + coalesce(d.cash_dividend, 0.0)) / (b.prev_raw_close * coalesce(s.price_factor, 1.0))
        end as total_return_ratio
    from bars_ranked b
    left join split_factor s
        on s.ex_date = b.date
    left join dividend_factor d
        on d.ex_date = b.date
),

final as (
    select
        date,
        cast(case when total_return_ratio > 0 then ln(total_return_ratio) else null end as double) as log_return,
        current_timestamp as loaded_at
    from returns_calc
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
