{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='__fam_ttm_periodic',
        tags=['layer::curated', 'internal']
    )
}}

{{ fam_ttm_body(statement_rel=ref('__fam_statement_periodic')) }}
