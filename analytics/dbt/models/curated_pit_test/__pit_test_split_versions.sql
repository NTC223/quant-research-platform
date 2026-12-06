{{
    config(materialized='table', file_format='iceberg', schema='curated_pit_test',
           alias='__pit_test_split_versions', tags=['layer::curated_pit_test', 'test'])
}}

select security_id, split_effective_date, numerator * 3 as numerator, denominator,
       split_effective_date as known_from, split_effective_date as source_run_date
from {{ ref('pit_seed_stock_split') }}
union all
select security_id, split_effective_date, numerator, denominator,
       date_add(split_effective_date, 30) as known_from, date_add(split_effective_date, 30) as source_run_date
from {{ ref('pit_seed_stock_split') }}
