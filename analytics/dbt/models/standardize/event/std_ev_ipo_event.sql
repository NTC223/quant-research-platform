{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ev_ipo_event',
        tags=['layer::standardize', 'domain::event']
    )
}}

{{ std_simple_model(
    source_table='raw_sharadar_actions',
    natural_key=['date', 'action', 'ticker', 'name', 'contraticker', 'contraname'],
    resolve='SEP',
    key_cols=['security_id', 'listing_date'],

    columns={
        'listing_date': 'date',
        'vendor_market_cap': 'cast(value * 1000000 as decimal(28,4))',
    },
    known_from_expr='listing_date',
    where="action = 'listed'"
) }}
