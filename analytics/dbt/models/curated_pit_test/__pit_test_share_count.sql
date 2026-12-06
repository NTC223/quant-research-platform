{{
    config(materialized='table', file_format='iceberg', schema='curated_pit_test',
           alias='__pit_test_share_count', tags=['layer::curated_pit_test', 'test'])
}}

{{ fam_share_count_body(
    share_count_rel=ref('pit_seed_share_count'),
    security_rel=ref('pit_seed_security'),
    price_rel=ref('pit_seed_stmt_split')
) }}
