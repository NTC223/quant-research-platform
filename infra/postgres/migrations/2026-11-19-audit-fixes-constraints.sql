BEGIN;

ALTER TABLE pool.mega_alpha_input DROP CONSTRAINT IF EXISTS mega_alpha_input_alpha_id_fkey;
ALTER TABLE pool.mega_alpha_input DROP CONSTRAINT IF EXISTS mega_alpha_input_os_run_id_fkey;
ALTER TABLE pool.mega_alpha_input DROP CONSTRAINT IF EXISTS mega_alpha_input_member_fkey;
ALTER TABLE pool.mega_alpha_input DROP CONSTRAINT IF EXISTS mega_alpha_input_os_run_fkey;
ALTER TABLE pool.mega_alpha_input
    ADD CONSTRAINT mega_alpha_input_member_fkey
    FOREIGN KEY (alpha_id) REFERENCES pool.member (alpha_id);
ALTER TABLE pool.mega_alpha_input
    ADD CONSTRAINT mega_alpha_input_os_run_fkey
    FOREIGN KEY (os_run_id, alpha_id) REFERENCES research.alpha_runs (id, alpha_id);

ALTER TABLE pool.stop_param_history DROP CONSTRAINT IF EXISTS stop_param_history_pkey;
ALTER TABLE pool.stop_param_history DROP COLUMN IF EXISTS superseded_at;
ALTER TABLE pool.stop_param_history
    ADD CONSTRAINT stop_param_history_pkey PRIMARY KEY (alpha_id, frozen_at);

ALTER TABLE research.alpha_submission DROP CONSTRAINT IF EXISTS alpha_submission_os_deferred_check;
ALTER TABLE research.alpha_submission
    ADD CONSTRAINT alpha_submission_os_deferred_check
    CHECK (os_deferred_since IS NULL OR (stage = 'os' AND verdict IS NULL));

COMMIT;
