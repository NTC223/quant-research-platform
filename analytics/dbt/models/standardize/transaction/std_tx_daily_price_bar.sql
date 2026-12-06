{{
    config(
        materialized='incremental',
        full_refresh=false,
        incremental_strategy='insert_overwrite',
        partition_by=['months(trade_date)'],
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_tx_daily_price_bar',
        tags=['layer::standardize', 'domain::transaction']
    )
}}

with live_stocks as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_stocks')) }}
    {% if is_incremental() %}
    where _sv.origin_date >= coalesce({{ rewrite_floor('sharadar', 'stocks') }}, date '0001-01-01')
    {% endif %}
),

live_funds as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_funds')) }}
    {% if is_incremental() %}
    where _sv.origin_date >= coalesce({{ rewrite_floor('sharadar', 'funds') }}, date '0001-01-01')
    {% endif %}
),

stocks_src as (
    select
        permaticker,
        ticker,
        date,
        split_adj_open,
        split_adj_high,
        split_adj_low,
        split_adj_close,
        split_adj_volume,
        close,
        raw_close,
        run_date,
        mode,
        requested_at,
        landing_key
    from live_stocks
    where ticker is not null and date is not null
    union all
    select
        permaticker,
        ticker,
        date,
        split_adj_open,
        split_adj_high,
        split_adj_low,
        split_adj_close,
        split_adj_volume,
        close,
        raw_close,
        run_date,
        mode,
        requested_at,
        landing_key
    from live_funds
    where ticker is not null and date is not null
),

{{ resolve_permaticker('stocks_src', ['SEP', 'SFP']) }},

price_src as (
    select
        security_id,
        date as trade_date,
        {{ to_raw_basis('split_adj_open', 'per_share') }} as raw_open,
        {{ to_raw_basis('split_adj_high', 'per_share') }} as raw_high,
        {{ to_raw_basis('split_adj_low', 'per_share') }} as raw_low,
        raw_close as raw_close,
        cast({{ to_raw_basis('split_adj_volume', 'share_count') }} as bigint) as raw_volume,
        close as vendor_adjusted_close,
        run_date,
        mode,
        requested_at,
        landing_key
    from _rpm_resolved
),

{{ bitemporal_version_chain(
    source_cte='price_src',
    key_cols=['security_id', 'trade_date'],
    fingerprint_cols=['raw_open', 'raw_high', 'raw_low', 'raw_close', 'raw_volume'],
    fingerprint_excluded_cols=['vendor_adjusted_close'],
    first_known_from_expr='trade_date',
    publication=var('publication')['sharadar.stocks']
) }}

select
    security_id,
    trade_date,
    raw_open,
    raw_high,
    raw_low,
    raw_close,
    raw_volume,
    vendor_adjusted_close,
    source_run_date,
    known_from,
    known_from_basis
from _bvc_versioned
