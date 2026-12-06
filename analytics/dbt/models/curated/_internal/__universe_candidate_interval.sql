{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='__universe_candidate_interval',
        tags=['layer::curated', 'internal']
    )
}}

{{ universe_candidate_intervals(source("raw", "raw_sharadar_tickers")) }}
