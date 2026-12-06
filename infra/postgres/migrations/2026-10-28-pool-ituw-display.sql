BEGIN;

ALTER TABLE research.pool_alpha_cusum ADD COLUMN IF NOT EXISTS ituw DOUBLE PRECISION;

COMMENT ON COLUMN research.pool_alpha_cusum.ituw IS 'ITuW ngày t (Spec I §5.4(1), chỉ hiển thị); NULL khi π̃ₜ ≥ 0';

COMMIT;
