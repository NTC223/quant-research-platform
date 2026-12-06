{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_macro_observation',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select
        series_id,
        observation_date,
        observation_value,
        vintage_date,
        known_from
    from {{ ref('std_cm_macro_observation') }}
)

select
    s.series_id,
    s.observation_date,
    s.observation_value,
    s.vintage_date,
    s.known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['s.series_id', 's.observation_date'], known_from_col='s.known_from') }}
from src as s
