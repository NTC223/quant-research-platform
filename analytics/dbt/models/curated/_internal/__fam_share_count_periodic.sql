{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='__fam_share_count_periodic',
        tags=['layer::curated', 'internal']
    )
}}

{{ fam_share_count_body(
    share_count_rel=ref('std_pd_share_count_observation'),
    security_rel=ref('std_pd_security'),
    price_rel=ref('__fam_price')
) }}
