SELECT
  f.security_id,
  f.listing_key,
  f.company_key,
  f.trade_date,
  f.raw_open,
  f.raw_high,
  f.raw_low,
  f.raw_close,
  f.raw_volume,
  f.raw_vwap,
  f.trade_count,
  f.known_from,
  s.current_symbol,
  s.security_name,
  s.issuer_category,
  s.is_primary_class,
  l.symbol,
  l.exchange_code,
  c.company_name,
  sec.sector,
  ind.industry,
  c.sic_code,
  c.country_code
FROM curated.curated_fact_alpaca_daily_bar f
LEFT JOIN curated.curated_dim_security s ON s.security_id = f.security_id
LEFT JOIN curated.curated_dim_listing l ON l.listing_key = f.listing_key
LEFT JOIN curated.curated_dim_company c ON c.company_key = f.company_key
LEFT JOIN curated.curated_dim_sector sec ON sec.sector_key = c.sector_key
LEFT JOIN curated.curated_dim_industry ind ON ind.industry_key = c.industry_key
WHERE f.is_current = true
