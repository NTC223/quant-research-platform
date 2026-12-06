{{
    config(materialized='table', file_format='iceberg', schema='curated_pit_test',
           alias='__pit_test_statement', tags=['layer::curated_pit_test', 'test'])
}}

{{ fam_statement_body(
    income_rel=ref('pit_seed_stmt_income'),
    balance_rel=ref('pit_seed_stmt_balance'),
    cashflow_rel=ref('pit_seed_stmt_cashflow'),
    security_rel=ref('pit_seed_security'),
    price_rel=ref('pit_seed_stmt_split'),
    document_rel=ref('pit_seed_stmt_document')
) }}
