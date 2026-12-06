{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_pd_market_index',
        tags=['layer::standardize', 'domain::product']
    )
}}

with declared as (
    select 'SP500' as index_symbol, 'S&P 500' as entity_name
),

normalized as (
    select
        upper(trim(entity_name)) as entity_name_key,
        entity_name,
        index_symbol
    from declared
),

ranked as (
    select
        *,
        row_number() over (
            partition by entity_name_key
            order by index_symbol asc, entity_name asc
        ) as rn
    from normalized
)

select
    index_symbol,
    entity_name_key,
    entity_name
from ranked
where rn = 1
