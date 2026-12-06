{{
    config(
        materialized='view',
        schema=var('env_standardize'),
        alias='std_cm_rewrite_floor_probe',
        tags=['layer::standardize', 'domain::common']
    )
}}

select {{ rewrite_floor('sharadar', 'stocks') }} as floor_date
