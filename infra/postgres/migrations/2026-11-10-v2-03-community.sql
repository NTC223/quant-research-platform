BEGIN;

ALTER TABLE IF EXISTS research.community_topics SET SCHEMA community;
ALTER TABLE IF EXISTS research.community_posts SET SCHEMA community;
ALTER TABLE IF EXISTS research.community_comments SET SCHEMA community;
ALTER TABLE IF EXISTS research.community_post_votes SET SCHEMA community;
ALTER TABLE IF EXISTS research.community_comment_votes SET SCHEMA community;
ALTER TABLE IF EXISTS research.help_categories SET SCHEMA community;
ALTER TABLE IF EXISTS research.help_articles SET SCHEMA community;
ALTER TABLE IF EXISTS research.challenge_points SET SCHEMA community;
ALTER TABLE IF EXISTS research.support_requests SET SCHEMA community;
ALTER TABLE IF EXISTS research.support_request_comments SET SCHEMA community;
ALTER TABLE IF EXISTS research.support_request_attachments SET SCHEMA community;

ALTER TABLE IF EXISTS community.community_topics RENAME TO topics;
ALTER TABLE IF EXISTS community.community_posts RENAME TO posts;
ALTER TABLE IF EXISTS community.community_comments RENAME TO comments;
ALTER TABLE IF EXISTS community.community_post_votes RENAME TO post_votes;
ALTER TABLE IF EXISTS community.community_comment_votes RENAME TO comment_votes;

ALTER TABLE community.topics DROP COLUMN IF EXISTS post_count;
ALTER TABLE community.posts
    DROP COLUMN IF EXISTS comment_count,
    DROP COLUMN IF EXISTS vote_count,
    DROP COLUMN IF EXISTS last_activity_at;
ALTER TABLE community.comments DROP COLUMN IF EXISTS vote_count;
ALTER TABLE community.support_requests DROP COLUMN IF EXISTS last_activity_at;

CREATE INDEX IF NOT EXISTS idx_support_requests_requester_created
    ON community.support_requests (requester_id, created_at DESC);

DROP INDEX IF EXISTS community.challenge_points_daily_uq;
DROP INDEX IF EXISTS community.idx_challenge_points_user_date;
ALTER TABLE community.challenge_points DROP CONSTRAINT IF EXISTS challenge_points_version_id_key;
ALTER TABLE community.challenge_points DROP CONSTRAINT IF EXISTS challenge_points_pkey CASCADE;
ALTER TABLE community.challenge_points
    DROP COLUMN IF EXISTS id,
    DROP COLUMN IF EXISTS version_id,
    DROP COLUMN IF EXISTS points_awarded,
    DROP COLUMN IF EXISTS submitted_at,
    DROP COLUMN IF EXISTS inputs;
ALTER TABLE community.challenge_points ADD PRIMARY KEY (user_id, et_date);

CREATE OR REPLACE FUNCTION community.challenge_points_append_only_fn()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'challenge_points là append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS challenge_points_append_only ON community.challenge_points;
CREATE TRIGGER challenge_points_append_only
    BEFORE UPDATE OR DELETE ON community.challenge_points
    FOR EACH ROW
    EXECUTE FUNCTION community.challenge_points_append_only_fn();

ALTER TABLE community.support_request_comments
    ADD CONSTRAINT support_request_comments_id_request_id_uq UNIQUE (id, request_id);

ALTER TABLE community.support_request_attachments
    DROP CONSTRAINT IF EXISTS support_request_attachments_comment_id_fkey;

ALTER TABLE community.support_request_attachments
    ADD CONSTRAINT support_request_attachments_comment_request_fkey
    FOREIGN KEY (comment_id, request_id) REFERENCES community.support_request_comments (id, request_id);

CREATE INDEX IF NOT EXISTS idx_posts_topic_active
    ON community.posts (topic_id) WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_comments_post_active
    ON community.comments (post_id) WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_post_votes_post_id
    ON community.post_votes (post_id);

CREATE INDEX IF NOT EXISTS idx_comment_votes_comment_id
    ON community.comment_votes (comment_id);

CREATE INDEX IF NOT EXISTS idx_support_request_comments_request_id
    ON community.support_request_comments (request_id);

COMMIT;
