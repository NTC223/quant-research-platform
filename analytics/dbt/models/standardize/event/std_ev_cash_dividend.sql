{{
    config(
        materialized='table',
        partition_by=['years(ex_dividend_date)'],
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ev_cash_dividend',
        tags=['layer::standardize', 'domain::event']
    )
}}

with {{ sharadar_action_rows(['dividend']) }},

live_stocks as (
    select permaticker, date, split_adj_close, raw_close, valid_from_run, valid_to_run
    from {{ source('raw', 'raw_sharadar_stocks') }}
),

live_funds as (
    select permaticker, date, split_adj_close, raw_close, valid_from_run, valid_to_run
    from {{ source('raw', 'raw_sharadar_funds') }}
),

all_prices as (
    select * from live_stocks
    union all
    select * from live_funds
),

{{ raw_basis_factor('_sar_rows', 'permaticker', 'date', 'run_date', 'before', 'factor', price_relation='all_prices') }},

dividends_src as (
    select
        r.security_id,
        r.date as ex_dividend_date,
        cast({{ to_raw_basis('r.value', 'per_share', 'r.factor_close', 'r.factor_closeunadj') }} as double) as dividend,
        r.run_date,
        r.mode,
        r.requested_at,
        r.landing_key
    from _rbf_factor_out r
),

{{ bitemporal_version_chain(

    source_cte='dividends_src',
    key_cols=['security_id', 'ex_dividend_date'],
    fingerprint_cols=['dividend'],
    first_known_from_expr='ex_dividend_date',
    publication=var('publication')['sharadar.actions']
) }}

select
    security_id,
    ex_dividend_date,
    dividend,
    source_run_date,
    known_from,
    known_from_basis
from _bvc_versioned
