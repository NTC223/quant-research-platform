SELECT
  f.cik,
  f.company_key,
  f.filing_date,
  f.event_code,
  f.known_from,
  c.company_name,
  sec.sector,
  ind.industry,
  c.sic_code,
  c.country_code,
  it.item_number,
  it.item_name
FROM curated.curated_fact_material_event f
LEFT JOIN curated.curated_dim_company c ON c.company_key = f.company_key
LEFT JOIN curated.curated_dim_sector sec ON sec.sector_key = c.sector_key
LEFT JOIN curated.curated_dim_industry ind ON ind.industry_key = c.industry_key
LEFT JOIN curated.curated_dim_material_event_item it ON it.event_code = f.event_code
WHERE f.is_current = true
