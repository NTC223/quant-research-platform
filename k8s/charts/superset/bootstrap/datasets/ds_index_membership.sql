SELECT
  f.index_symbol,
  f.security_id,
  f.valid_from,
  f.valid_to,
  f.is_active_member,
  f.announced_date,
  f.known_from,
  mi.entity_name AS index_name,
  s.current_symbol,
  s.security_name
FROM curated.curated_bridge_index_membership f
LEFT JOIN curated.curated_dim_market_index mi ON mi.index_symbol = f.index_symbol
LEFT JOIN curated.curated_dim_security s ON s.security_id = f.security_id
WHERE f.is_current = true
