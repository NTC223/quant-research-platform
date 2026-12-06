{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_dim_sic_code',
        tags=['layer::curated', 'star_table']
    )
}}

select
    sic_code,
    sic_description,
    sic_group,
    current_timestamp as loaded_at
from {{ ref('std_cm_industry_classification_system') }}
