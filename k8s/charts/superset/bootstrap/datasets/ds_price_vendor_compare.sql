SELECT
  p.security_id,
  s.current_symbol,
  s.security_name,
  p.trade_date,
  p.raw_close AS sharadar_close,
  a.raw_close AS alpaca_close,
  p.raw_volume AS sharadar_volume,
  a.raw_volume AS alpaca_volume
FROM curated.curated_fact_daily_price p
JOIN curated.curated_fact_alpaca_daily_bar a
  ON a.security_id = p.security_id AND a.trade_date = p.trade_date AND a.is_current = true
LEFT JOIN curated.curated_dim_security s ON s.security_id = p.security_id
WHERE p.is_current = true
