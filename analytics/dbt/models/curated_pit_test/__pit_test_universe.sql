{{
    config(materialized='table', file_format='iceberg', schema='curated_pit_test',
           alias='__pit_test_universe', tags=['layer::curated_pit_test', 'test'])
}}

{{ universe_membership_body(
    price_rel=ref('pit_seed_universe_bars'),
    dim_date_rel=ref('pit_seed_universe_trading_days'),
    security_rel=ref('pit_seed_security'),
    candidate_rel=ref('pit_seed_universe_candidate_interval'),
    window_days=3,
    top_n=3,
    include_adv_debug_columns=true
) }}
