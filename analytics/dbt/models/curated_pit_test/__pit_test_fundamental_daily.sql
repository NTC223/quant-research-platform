{{
    config(materialized='table', file_format='iceberg', schema='curated_pit_test',
           alias='__pit_test_fundamental_daily', tags=['layer::curated_pit_test', 'test'])
}}

{{ fam_fundamental_body(
    statement_rel=ref('__pit_test_statement'),
    share_count_rel=ref('__pit_test_share_count'),
    spine_rel=ref('pit_seed_fundamental_spine'),
    price_rel=ref('pit_seed_fundamental_price')
) }}
