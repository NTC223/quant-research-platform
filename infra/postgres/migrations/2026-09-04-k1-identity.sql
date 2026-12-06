ALTER TABLE users DROP COLUMN IF EXISTS hashed_password;

ALTER TABLE users DROP COLUMN IF EXISTS verification_token;
ALTER TABLE users DROP COLUMN IF EXISTS verification_sent_at;

ALTER TABLE users ALTER COLUMN full_name DROP NOT NULL;
