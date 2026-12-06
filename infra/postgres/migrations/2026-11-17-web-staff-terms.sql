DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'auth'
          AND table_name = 'web_staff'
          AND column_name = 'id'
    ) THEN
        ALTER TABLE auth.web_staff ADD COLUMN id BIGSERIAL;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
        WHERE c.conrelid = 'auth.web_staff'::regclass
          AND c.contype = 'p'
          AND a.attname = 'user_id'
    ) THEN
        ALTER TABLE auth.web_staff DROP CONSTRAINT web_staff_pkey;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'auth'
          AND t.relname = 'web_staff'
          AND c.contype = 'p'
    ) THEN
        ALTER TABLE auth.web_staff ADD PRIMARY KEY (id);
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_web_staff_active_user
    ON auth.web_staff (user_id)
    WHERE revoked_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_web_staff_user_granted
    ON auth.web_staff (user_id, granted_at DESC);
