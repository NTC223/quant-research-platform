ALTER TABLE research.backtest_info
  ADD COLUMN self_correlation_max numeric(10,6),
  ADD COLUMN self_correlation_min numeric(10,6),
  ADD COLUMN self_correlation_against_version_id bigint
    REFERENCES research.alphas_version(id) ON DELETE SET NULL,
  ADD COLUMN self_correlation_correlated_alphas jsonb,
  ADD COLUMN self_correlation_passed boolean,
  ADD COLUMN self_correlation_checked_at timestamptz,
  ADD COLUMN self_correlation_request_id text,
  ADD COLUMN self_correlation_error text;
