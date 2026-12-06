BEGIN;

ALTER TABLE pool.alpha_tracking DROP CONSTRAINT IF EXISTS alpha_tracking_alpha_id_trade_date_fkey;
ALTER TABLE pool.alpha_tracking
    ADD CONSTRAINT alpha_tracking_alpha_id_fkey FOREIGN KEY (alpha_id) REFERENCES pool.member(alpha_id);
ALTER TABLE pool.alpha_tracking
    ADD CONSTRAINT alpha_tracking_trade_date_fkey FOREIGN KEY (trade_date) REFERENCES pool.night(trade_date);

COMMIT;
