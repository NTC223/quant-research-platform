CREATE TABLE IF NOT EXISTS research.community_topics (
    id            BIGSERIAL PRIMARY KEY,
    slug          TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    description   TEXT,
    sort_order    INT NOT NULL DEFAULT 0,
    post_count    INT NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS research.community_posts (
    id               BIGSERIAL PRIMARY KEY,
    topic_id         BIGINT NOT NULL REFERENCES research.community_topics(id),
    author_id        BIGINT NOT NULL REFERENCES research.users(id),
    title            TEXT NOT NULL,
    slug             TEXT NOT NULL,
    body             TEXT NOT NULL,
    comment_count    INT NOT NULL DEFAULT 0,
    vote_count       INT NOT NULL DEFAULT 0,
    last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by       BIGINT REFERENCES research.users(id) ON DELETE SET NULL,
    deleted_at       TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS research.community_comments (
    id            BIGSERIAL PRIMARY KEY,
    post_id       BIGINT NOT NULL REFERENCES research.community_posts(id),
    author_id     BIGINT NOT NULL REFERENCES research.users(id),
    body          TEXT NOT NULL,
    vote_count    INT NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by    BIGINT REFERENCES research.users(id) ON DELETE SET NULL,
    deleted_at    TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS research.community_post_votes (
    post_id     BIGINT NOT NULL REFERENCES research.community_posts(id),
    user_id     BIGINT NOT NULL REFERENCES research.users(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (post_id, user_id)
);

CREATE TABLE IF NOT EXISTS research.community_comment_votes (
    comment_id  BIGINT NOT NULL REFERENCES research.community_comments(id),
    user_id     BIGINT NOT NULL REFERENCES research.users(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (comment_id, user_id)
);

INSERT INTO research.community_topics (slug, name, description, sort_order) VALUES
    ('general-discussion', 'General Discussion', 'Thảo luận chung về nền tảng, alpha, dữ liệu.', 1),
    ('vietnam-users-forum', 'Vietnam Users Forum', 'Khu vực dành cho người dùng Việt Nam.', 2)
ON CONFLICT (slug) DO NOTHING;
