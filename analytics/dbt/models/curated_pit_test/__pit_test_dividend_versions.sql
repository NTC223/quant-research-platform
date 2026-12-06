{{
    config(materialized='table', file_format='iceberg', schema='curated_pit_test',
           alias='__pit_test_dividend_versions', tags=['layer::curated_pit_test', 'test'])
}}

select security_id, ex_dividend_date, dividend * 7 as dividend,
       ex_dividend_date as known_from, ex_dividend_date as source_run_date
from {{ ref('pit_seed_cash_dividend') }}
union all
select security_id, ex_dividend_date, dividend,
       date_add(ex_dividend_date, 30) as known_from, date_add(ex_dividend_date, 30) as source_run_date
from {{ ref('pit_seed_cash_dividend') }}
