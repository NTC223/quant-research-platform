SELECT
  f.security_id,
  f.listing_key,
  f.company_key,
  f.filing_date,
  f.form_type,
  f.row_number,
  f.insider_key,
  f.officer_title,
  f.is_director,
  f.is_officer,
  f.is_ten_percent_owner,
  f.transaction_date,
  f.security_ad_code,
  f.transaction_code,
  f.is_holding_report,
  f.shares_owned_before_transaction,
  f.transaction_shares,
  f.signed_transaction_shares,
  f.shares_owned_following_transaction,
  f.transaction_price_per_share,
  f.transaction_value,
  f.signed_transaction_value,
  f.security_title,
  f.direct_or_indirect,
  f.nature_of_ownership,
  f.date_exercisable,
  f.price_exercisable,
  f.expiration_date,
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
  c.country_code,
  ins.owner_name,
  tt.description AS transaction_description,
  tt.category AS transaction_category
FROM curated.curated_fact_insider_transaction f
LEFT JOIN curated.curated_dim_security s ON s.security_id = f.security_id
LEFT JOIN curated.curated_dim_listing l ON l.listing_key = f.listing_key
LEFT JOIN curated.curated_dim_company c ON c.company_key = f.company_key
LEFT JOIN curated.curated_dim_sector sec ON sec.sector_key = c.sector_key
LEFT JOIN curated.curated_dim_industry ind ON ind.industry_key = c.industry_key
LEFT JOIN curated.curated_dim_corporate_insider ins ON ins.insider_key = f.insider_key
LEFT JOIN curated.curated_dim_insider_transaction_type tt ON tt.transaction_code = f.transaction_code
WHERE f.is_current = true
