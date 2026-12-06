select
    security_id,
    trade_date,
    raw_vwap,
    raw_close,
    vendor_symbol
from {{ ref('std_tx_alpaca_daily_bar') }}
where (raw_vwap / raw_close) < 0.5
   or (raw_vwap / raw_close) > 2.0
   or raw_vwap is null
   or raw_close is null
