CREATE TABLE IF NOT EXISTS research.support_requests (
    id               BIGSERIAL PRIMARY KEY,
    requester_id     BIGINT NOT NULL REFERENCES research.users(id),
    subject          TEXT NOT NULL CHECK (char_length(subject) <= 255),
    description      TEXT NOT NULL,
    help_type        TEXT NOT NULL CHECK (help_type IN ('question', 'bug', 'feature')),
    category         TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'awaiting_reply', 'solved')),
    priority         TEXT CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
    assignee_id      BIGINT REFERENCES research.users(id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS research.support_request_comments (
    id         BIGSERIAL PRIMARY KEY,
    request_id BIGINT NOT NULL REFERENCES research.support_requests(id),
    author_id  BIGINT NOT NULL REFERENCES research.users(id),
    body       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS research.support_request_attachments (
    id           BIGSERIAL PRIMARY KEY,
    request_id   BIGINT NOT NULL REFERENCES research.support_requests(id),
    comment_id   BIGINT REFERENCES research.support_request_comments(id),
    uploader_id  BIGINT NOT NULL REFERENCES research.users(id),
    object_key   TEXT NOT NULL,
    filename     TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes   BIGINT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_support_requests_requester_last_activity
    ON research.support_requests (requester_id, last_activity_at DESC);

CREATE INDEX IF NOT EXISTS idx_support_requests_status
    ON research.support_requests (status);

CREATE INDEX IF NOT EXISTS idx_support_request_comments_request_created
    ON research.support_request_comments (request_id, created_at);

CREATE INDEX IF NOT EXISTS idx_support_request_attachments_request_id
    ON research.support_request_attachments (request_id);
