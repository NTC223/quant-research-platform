SELECT
  f.reporting_security_id,
  f.observation_date,
  f.filing_date,
  f.outstanding_shares,
  f.known_from,
  f.share_factor,
  f.company_key,
  s.current_symbol,
  s.security_name,
  s.issuer_category,
  s.is_primary_class,
  c.company_name,
  sec.sector,
  ind.industry,
  c.sic_code,
  c.country_code
FROM curated.curated_fact_share_count f
LEFT JOIN curated.curated_dim_security s ON s.security_id = f.reporting_security_id
LEFT JOIN curated.curated_dim_company c ON c.company_key = f.company_key
LEFT JOIN curated.curated_dim_sector sec ON sec.sector_key = c.sector_key
LEFT JOIN curated.curated_dim_industry ind ON ind.industry_key = c.industry_key
WHERE f.is_current = true
