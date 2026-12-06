SELECT
  f.cik,
  f.company_key,
  f.filing_date,
  f.known_from,
  c.company_name,
  sec.sector,
  ind.industry,
  c.sic_code,
  c.country_code
FROM curated.curated_fact_earnings_announcement f
LEFT JOIN curated.curated_dim_company c ON c.company_key = f.company_key
LEFT JOIN curated.curated_dim_sector sec ON sec.sector_key = c.sector_key
LEFT JOIN curated.curated_dim_industry ind ON ind.industry_key = c.industry_key
WHERE f.is_current = true
