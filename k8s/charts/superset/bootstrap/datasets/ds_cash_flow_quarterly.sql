SELECT
  f.reporting_security_id,
  f.document_key,
  f.fiscal_year,
  f.period,
  f.operating_cash_flow,
  f.investing_cash_flow,
  f.financing_cash_flow,
  f.capital_expenditure,
  f.net_business_acquisitions,
  f.net_investment_acquisitions,
  f.net_debt_issuance,
  f.net_equity_issuance,
  f.dividends_paid,
  f.fx_effect_on_cash,
  f.net_change_in_cash,
  f.stock_based_compensation,
  f.depreciation_and_amortization,
  f.known_from,
  f.company_key,
  d.filing_date,
  d.period_end_date,
  d.calendar_date,
  d.reported_currency,
  s.current_symbol,
  s.security_name,
  s.issuer_category,
  s.is_primary_class,
  c.company_name,
  sec.sector,
  ind.industry,
  c.sic_code,
  c.country_code
FROM curated.curated_fact_cash_flow f
LEFT JOIN curated.curated_dim_financial_report_document d ON d.document_key = f.document_key
LEFT JOIN curated.curated_dim_security s ON s.security_id = f.reporting_security_id
LEFT JOIN curated.curated_dim_company c ON c.company_key = f.company_key
LEFT JOIN curated.curated_dim_sector sec ON sec.sector_key = c.sector_key
LEFT JOIN curated.curated_dim_industry ind ON ind.industry_key = c.industry_key
WHERE f.is_current = true
  AND f.period <> 'FY'
