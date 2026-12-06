{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='__fam_statement_periodic',
        tags=['layer::curated', 'internal']
    )
}}

{{ fam_statement_body(
    income_rel=ref('std_ac_income_statement'),
    balance_rel=ref('std_ac_balance_sheet_statement'),
    cashflow_rel=ref('std_ac_cash_flow_statement'),
    security_rel=ref('std_pd_security'),
    price_rel=ref('__fam_price'),
    document_rel=ref('std_do_financial_report_document')
) }}
