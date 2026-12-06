{{
    config(
        materialized='table',
        file_format='iceberg',
        schema='curated_pit_test',
        alias='__pit_test_ttm',
        tags=['layer::curated_pit_test', 'test']
    )
}}

{{ fam_ttm_body(statement_rel=ref('__pit_test_statement')) }}
