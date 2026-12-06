ALTER TABLE community.posts ADD COLUMN IF NOT EXISTS pin_order SMALLINT;
ALTER TABLE community.posts DROP CONSTRAINT IF EXISTS community_posts_pin_order_check;
ALTER TABLE community.posts ADD CONSTRAINT community_posts_pin_order_check
    CHECK (pin_order IS NULL OR pin_order BETWEEN 1 AND 3);
CREATE UNIQUE INDEX IF NOT EXISTS uq_community_posts_topic_pin
    ON community.posts (topic_id, pin_order)
    WHERE pin_order IS NOT NULL AND deleted_at IS NULL;
