{{
    config(
        materialized='incremental',
        full_refresh=false,
        incremental_strategy='insert_overwrite',
        partition_by=['months(trade_date)'],
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_tx_alpaca_daily_bar',
        tags=['layer::standardize', 'domain::transaction']
    )
}}

with alpaca_latest as (
    select
        symbol,
        date,
        raw_open,
        raw_high,
        raw_low,
        raw_close,
        raw_volume,
        raw_vwap,
        trade_count,
        valid_from_run as source_run_date
    from {{ source('raw', 'raw_alpaca_daily_bars') }}
    where valid_to_run is null
      and raw_close is not null and raw_close > 0
      and raw_vwap is not null and raw_vwap > 0
      and (raw_vwap / raw_close) between 0.5 and 2.0
      {% if is_incremental() %}
      and origin_date >= coalesce({{ rewrite_floor('alpaca', 'daily_bars') }}, date '0001-01-01')
      {% endif %}
),

sec_current as (
    select
        security_id,
        identifier_value as symbol,
        row_number() over (
            partition by security_id
            order by case when valid_to is null then 0 else 1 end, valid_from desc, identifier_value
        ) as rn
    from {{ ref('std_pd_security_identifier') }}
    where scheme = 'ticker'
      and identifier_value is not null and trim(identifier_value) <> ''
),

cand_current as (
    select
        security_id,
        symbol
    from sec_current
    where rn = 1
),

change_old as (
    select
        security_id,
        old_symbol as symbol
    from {{ ref('std_ev_symbol_change_event') }}
    where old_symbol is not null and trim(old_symbol) <> ''
),

change_new as (
    select
        security_id,
        new_symbol as symbol
    from {{ ref('std_ev_symbol_change_event') }}
    where new_symbol is not null and trim(new_symbol) <> ''
),

raw_symbols as (
    select security_id, symbol from cand_current
    union all
    select security_id, symbol from change_old
    union all
    select security_id, symbol from change_new
),

base_symbols as (
    select distinct
        security_id,
        symbol
    from raw_symbols
),

cand_exact as (
    select
        security_id,
        symbol as candidate_symbol
    from base_symbols
),

cand_stripped_digits as (
    select
        security_id,
        regexp_replace(symbol, '[0-9]+$', '') as candidate_symbol
    from base_symbols
),

cand_stripped_q as (
    select
        security_id,
        substring(symbol, 1, 4) as candidate_symbol
    from base_symbols
    where length(symbol) = 5 and symbol like '%Q'
),

candidates_unioned as (
    select security_id, candidate_symbol from cand_exact
    union all
    select security_id, candidate_symbol from cand_stripped_digits
    union all
    select security_id, candidate_symbol from cand_stripped_q
),

candidates as (
    select distinct
        security_id,
        candidate_symbol
    from candidates_unioned
    where candidate_symbol rlike '^[A-Z]{1,5}(\\.[A-Z])?$'
),

price_bars_versioned as (
    select
        security_id,
        trade_date,
        raw_close,
        row_number() over (
            partition by security_id, trade_date
            order by source_run_date desc
        ) as rn
    from {{ ref('std_tx_daily_price_bar') }}
    where raw_close is not null and raw_close > 0
      {% if is_incremental() %}
      and trade_date >= coalesce({{ rewrite_floor('alpaca', 'daily_bars') }}, date '0001-01-01')
      {% endif %}
),

price_bars as (
    select
        security_id,
        trade_date,
        raw_close
    from price_bars_versioned
    where rn = 1
),

matched_bars as (
    select
        p.security_id,
        p.trade_date,
        a.symbol as vendor_symbol,
        cast(a.raw_open as double) as raw_open,
        cast(a.raw_high as double) as raw_high,
        cast(a.raw_low as double) as raw_low,
        cast(a.raw_close as double) as raw_close,
        cast(a.raw_volume as double) as raw_volume,
        cast(a.raw_vwap as double) as raw_vwap,
        cast(a.trade_count as bigint) as trade_count,
        a.source_run_date,
        p.trade_date as known_from,
        'business_date' as known_from_basis,
        row_number() over (
            partition by p.security_id, p.trade_date
            order by abs(a.raw_close - p.raw_close) asc, a.symbol asc
        ) as rn
    from candidates c
    join alpaca_latest a
      on a.symbol = c.candidate_symbol
    join price_bars p
      on p.security_id = c.security_id
     and p.trade_date = a.date
    where abs(a.raw_close - p.raw_close) <= 0.005 * p.raw_close
)

select
    security_id,
    trade_date,
    vendor_symbol,
    raw_open,
    raw_high,
    raw_low,
    raw_close,
    raw_volume,
    raw_vwap,
    trade_count,
    source_run_date,
    known_from,
    known_from_basis
from matched_bars
where rn = 1
