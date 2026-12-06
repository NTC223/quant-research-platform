SELECT
  f.series_id,
  f.observation_date,
  f.observation_value,
  f.vintage_date,
  f.known_from,
  ms.field_name,
  ms.frequency,
  ms.unit,
  ms.tenor
FROM curated.curated_fact_macro_observation f
LEFT JOIN curated.curated_dim_macro_series ms ON ms.series_id = f.series_id
WHERE f.is_current = true
