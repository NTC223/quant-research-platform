CREATE INDEX IF NOT EXISTS idx_alpha_runs_alpha_id
    ON research.alpha_runs (alpha_id);

CREATE INDEX IF NOT EXISTS idx_alpha_submission_alpha_id
    ON research.alpha_submission (alpha_id, id DESC);

CREATE INDEX IF NOT EXISTS idx_self_correlation_check_run_id
    ON research.self_correlation_check (run_id, checked_at DESC);

CREATE INDEX IF NOT EXISTS idx_users_email_lower
    ON auth.users (LOWER(email));

CREATE INDEX IF NOT EXISTS idx_users_keycloak_id
    ON auth.users (keycloak_id)
    WHERE keycloak_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_alpha_ranking_session_score
    ON pool.alpha_ranking (session_d, rank_score DESC);

CREATE INDEX IF NOT EXISTS idx_alpha_runs_real
    ON research.alpha_runs (trigger_type, created_at DESC)
    WHERE trigger_type IN ('os_validation', 'schedule');

CREATE INDEX IF NOT EXISTS idx_pool_alpha_target_trade_date
    ON pool.alpha_target (trade_date);

CREATE INDEX IF NOT EXISTS idx_community_posts_created_at
    ON community.posts (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_community_comments_created_at
    ON community.comments (created_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS uq_community_posts_topic_pin
    ON community.posts (topic_id, pin_order)
    WHERE pin_order IS NOT NULL AND deleted_at IS NULL;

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

CREATE UNIQUE INDEX IF NOT EXISTS uq_web_staff_active_user
    ON auth.web_staff (user_id)
    WHERE revoked_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_web_staff_user_granted
    ON auth.web_staff (user_id, granted_at DESC);

CREATE INDEX IF NOT EXISTS idx_web_staff_audit_created_at
    ON auth.web_staff_audit (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_web_staff_audit_actor_created_at
    ON auth.web_staff_audit (actor_user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_pool_night_node_state
    ON pool.night_node (session_d, state);
