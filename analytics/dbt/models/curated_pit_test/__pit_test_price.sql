{{
    config(materialized='table', file_format='iceberg', schema='curated_pit_test',
           alias='__pit_test_price', tags=['layer::curated_pit_test', 'test'])
}}

{{ fam_price_body(
    bars_rel=ref('pit_seed_price_bar'),
    split_rel=ref('__pit_test_split_versions'),
    dividend_rel=ref('__pit_test_dividend_versions'),
    spinoff_rel=ref('__pit_test_spinoff_versions'),
    next_trading_day_rel=ref('pit_seed_next_trading_day')
) }}
