{{
    config(
        materialized='incremental',
        full_refresh=false,
        incremental_strategy='insert_overwrite',
        partition_by=['months(trade_date)'],
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ac_valuation_metric',
        tags=['layer::standardize', 'domain::accounting']
    )
}}

{{ std_simple_model(
    source_table='raw_sharadar_daily',
    natural_key=['ticker', 'date'],
    resolve='SEP',
    key_cols=['security_id', 'trade_date'],

    columns={
        'trade_date': 'date',
        'enterprise_value': 'cast(ev * 1000000 as decimal(28,4))',
        'market_cap': 'cast(marketcap * 1000000 as decimal(28,4))',
        'vendor_evebit': 'evebit',
        'vendor_evebitda': 'evebitda',
        'vendor_pe': 'pe',
        'vendor_pb': 'pb',
        'vendor_ps': 'ps',
    },
    known_from_expr='trade_date',
    rewrite=('sharadar', 'daily')
) }}
