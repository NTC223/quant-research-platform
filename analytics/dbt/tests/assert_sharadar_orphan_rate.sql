{{ config(severity='warn') }}

with {{ sharadar_orphan_breakdown() }}

select *
from _sob_breakdown
where not_in_tickers_rate > threshold
