{{
    config(materialized='table', file_format='iceberg', schema='curated_pit_test',
           alias='__pit_test_spinoff_versions', tags=['layer::curated_pit_test', 'test'])
}}

select security_id, spinoff_date, 'SPN' as spunoff_symbol, spinoff_value_per_share * 7 as spinoff_value_per_share,
       spinoff_date as known_from, spinoff_date as source_run_date
from {{ ref('pit_seed_spinoff') }}
union all
select security_id, spinoff_date, 'SPN' as spunoff_symbol, spinoff_value_per_share,
       date_add(spinoff_date, 30) as known_from, date_add(spinoff_date, 30) as source_run_date
from {{ ref('pit_seed_spinoff') }}
