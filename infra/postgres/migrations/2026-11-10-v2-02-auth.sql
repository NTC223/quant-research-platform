BEGIN;

DROP TABLE IF EXISTS research.login_history CASCADE;
DROP TABLE IF EXISTS research.login_sessions CASCADE;
DROP TABLE IF EXISTS research.api_tokens CASCADE;
DROP TABLE IF EXISTS research.user_roles CASCADE;
DROP TABLE IF EXISTS research.role_permissions CASCADE;
DROP TABLE IF EXISTS research.roles CASCADE;
DROP TABLE IF EXISTS research.permissions CASCADE;

ALTER TABLE IF EXISTS research.users SET SCHEMA auth;
ALTER TABLE IF EXISTS research.user_profiles SET SCHEMA auth;
ALTER TABLE IF EXISTS research.web_staff SET SCHEMA auth;
ALTER TABLE IF EXISTS research.web_staff_audit SET SCHEMA auth;

ALTER TABLE auth.users
    DROP COLUMN IF EXISTS full_name,
    DROP COLUMN IF EXISTS sex,
    DROP COLUMN IF EXISTS region,
    DROP COLUMN IF EXISTS type,
    DROP COLUMN IF EXISTS status,
    DROP COLUMN IF EXISTS joining_date,
    DROP COLUMN IF EXISTS last_working_day,
    DROP COLUMN IF EXISTS last_login,
    DROP COLUMN IF EXISTS is_superuser,
    DROP COLUMN IF EXISTS country,
    DROP COLUMN IF EXISTS timezone,
    DROP COLUMN IF EXISTS use_case,
    DROP COLUMN IF EXISTS created_by,
    DROP COLUMN IF EXISTS updated_by,
    DROP COLUMN IF EXISTS deleted_at,
    DROP COLUMN IF EXISTS hashed_password,
    DROP COLUMN IF EXISTS verification_token;

COMMIT;
