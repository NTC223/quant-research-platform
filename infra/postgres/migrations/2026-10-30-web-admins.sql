BEGIN;

CREATE TABLE IF NOT EXISTS research.web_staff (
    user_id     BIGINT PRIMARY KEY REFERENCES research.users(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CONSTRAINT web_staff_role_check CHECK (role IN ('moderator', 'lead')),
    granted_by  BIGINT REFERENCES research.users(id) ON DELETE SET NULL,
    granted_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    revoked_at  TIMESTAMPTZ,
    revoked_by  BIGINT REFERENCES research.users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS research.web_staff_audit (
    id            BIGSERIAL PRIMARY KEY,
    actor_user_id BIGINT REFERENCES research.users(id) ON DELETE SET NULL,
    actor_kind    TEXT NOT NULL CONSTRAINT web_staff_audit_actor_kind_check CHECK (actor_kind IN ('staff', 'cli')),
    action        TEXT NOT NULL,
    target_type   TEXT NOT NULL,
    target_id     BIGINT,
    before        JSONB,
    after         JSONB,
    reason        TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE research.community_posts
    ADD COLUMN IF NOT EXISTS deleted_by BIGINT REFERENCES research.users(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS deletion_reason TEXT,
    ADD COLUMN IF NOT EXISTS deletion_note TEXT;

DO $$
BEGIN
    ALTER TABLE research.community_posts
        ADD CONSTRAINT community_posts_deletion_reason_check
        CHECK (deletion_reason IN ('spam', 'harassment', 'inappropriate', 'private_info', 'off_topic', 'other'));
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

ALTER TABLE research.community_comments
    ADD COLUMN IF NOT EXISTS deleted_by BIGINT REFERENCES research.users(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS deletion_reason TEXT,
    ADD COLUMN IF NOT EXISTS deletion_note TEXT;

DO $$
BEGIN
    ALTER TABLE research.community_comments
        ADD CONSTRAINT community_comments_deletion_reason_check
        CHECK (deletion_reason IN ('spam', 'harassment', 'inappropriate', 'private_info', 'off_topic', 'other'));
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS idx_community_posts_created_at
    ON research.community_posts (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_community_comments_created_at
    ON research.community_comments (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_web_staff_audit_created_at
    ON research.web_staff_audit (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_web_staff_audit_actor_created_at
    ON research.web_staff_audit (actor_user_id, created_at DESC);

COMMIT;
