SELECT
  f.reporting_security_id,
  f.document_key,
  f.fiscal_year,
  f.period,
  f.revenue,
  f.cost_of_revenue,
  f.gross_profit,
  f.research_and_development_expenses,
  f.selling_general_and_administrative_expenses,
  f.operating_expenses,
  f.operating_income,
  f.interest_expense,
  f.ebit,
  f.ebitda,
  f.income_before_tax,
  f.income_tax_expense,
  f.net_income_consolidated,
  f.net_income_noncontrolling,
  f.net_income,
  f.preferred_dividends_impact,
  f.net_income_common,
  f.net_income_from_discontinued_operations,
  f.eps_basic,
  f.eps_diluted,
  f.weighted_average_shs_out,
  f.weighted_average_shs_out_dil,
  f.dividends_per_share,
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
FROM curated.curated_fact_income_statement f
LEFT JOIN curated.curated_dim_financial_report_document d ON d.document_key = f.document_key
LEFT JOIN curated.curated_dim_security s ON s.security_id = f.reporting_security_id
LEFT JOIN curated.curated_dim_company c ON c.company_key = f.company_key
LEFT JOIN curated.curated_dim_sector sec ON sec.sector_key = c.sector_key
LEFT JOIN curated.curated_dim_industry ind ON ind.industry_key = c.industry_key
WHERE f.is_current = true
  AND f.period <> 'FY'
