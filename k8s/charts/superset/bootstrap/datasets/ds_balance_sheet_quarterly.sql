SELECT
  f.reporting_security_id,
  f.document_key,
  f.fiscal_year,
  f.period,
  f.total_assets,
  f.current_assets,
  f.non_current_assets,
  f.cash_and_equivalents,
  f.investments,
  f.investments_current,
  f.investments_non_current,
  f.receivables,
  f.inventory,
  f.property_plant_equipment_net,
  f.goodwill_and_intangibles,
  f.tax_assets,
  f.total_liabilities,
  f.current_liabilities,
  f.non_current_liabilities,
  f.payables,
  f.deferred_revenue,
  f.deposits,
  f.total_debt,
  f.debt_current,
  f.debt_non_current,
  f.tax_liabilities,
  f.equity_parent,
  f.retained_earnings,
  f.accumulated_other_comprehensive_income,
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
FROM curated.curated_fact_balance_sheet f
LEFT JOIN curated.curated_dim_financial_report_document d ON d.document_key = f.document_key
LEFT JOIN curated.curated_dim_security s ON s.security_id = f.reporting_security_id
LEFT JOIN curated.curated_dim_company c ON c.company_key = f.company_key
LEFT JOIN curated.curated_dim_sector sec ON sec.sector_key = c.sector_key
LEFT JOIN curated.curated_dim_industry ind ON ind.industry_key = c.industry_key
WHERE f.is_current = true
  AND f.period <> 'FY'
