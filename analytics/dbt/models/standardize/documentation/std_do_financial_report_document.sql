{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_do_financial_report_document',
        tags=['layer::standardize', 'domain::documentation']
    )
}}

{{ std_fundamentals_model(
    columns={
        'report_dimension': 'dimension',
    },
    is_document=true
) }}
