import { http, HttpResponse } from 'msw';

import type { components } from '@/lib/api/schema';

type AdminMeResponse = components['schemas']['AdminMeResponse'];
type StaffListResponse = components['schemas']['StaffListResponse'];
type CandidateListResponse = components['schemas']['CandidateListResponse'];
type QueueResponse = components['schemas']['QueueResponse'];
type RemovedListResponse = components['schemas']['RemovedListResponse'];
type RemovalReasonItem = components['schemas']['RemovalReasonItem'];
type OverviewResponse = components['schemas']['OverviewResponse'];
type AdminTopicListResponse = components['schemas']['AdminTopicListResponse'];
type AdminCategoryListResponse = components['schemas']['AdminCategoryListResponse'];
type AdminArticleListResponse = components['schemas']['AdminArticleListResponse'];
type AuditListResponse = components['schemas']['AuditListResponse'];

export const adminMeModeratorFixture: AdminMeResponse = {
  user_id: 2,
  username: 'researcher02',
  role: 'moderator',
};

export const adminMeLeadFixture: AdminMeResponse = {
  user_id: 1,
  username: 'researcher01',
  role: 'lead',
};

export const removalReasonsFixture: RemovalReasonItem[] = [
  { value: 'spam', label: 'Spam' },
  { value: 'harassment', label: 'Harassment or abuse' },
  { value: 'inappropriate', label: 'Inappropriate content' },
  { value: 'private_info', label: "Shares someone else's private information or alpha" },
  { value: 'off_topic', label: 'Off-topic or duplicate' },
  { value: 'other', label: 'Other' },
];

export const staffListFixture: StaffListResponse = {
  items: [
    {
      user_id: 1,
      username: 'researcher01',
      full_name: 'Nguyen Van A',
      email: 'researcher01@sunstack.org',
      role: 'lead',
      granted_by: null,
      granted_by_username: null,
      granted_at: '2026-10-30T00:00:00Z',
      revoked_at: null,
      revoked_by: null,
      terms: [],
    },
    {
      user_id: 2,
      username: 'researcher02',
      full_name: 'Tran Thi B',
      email: 'researcher02@sunstack.org',
      role: 'moderator',
      granted_by: 1,
      granted_by_username: 'researcher01',
      granted_at: '2026-10-30T01:00:00Z',
      revoked_at: null,
      revoked_by: null,
      terms: [],
    },
  ],
};

export const candidatesFixture: CandidateListResponse = {
  items: [
    {
      user_id: 4,
      username: 'researcher04',
      email: 'researcher04@sunstack.org',
      full_name: 'Pham Van D',
      active_role: null,
    },
    {
      user_id: 2,
      username: 'researcher02',
      email: 'researcher02@sunstack.org',
      full_name: 'Tran Thi B',
      active_role: 'moderator',
    },
  ],
};

export const queueFixture: QueueResponse = {
  items: [
    {
      id: 101,
      kind: 'post',
      post_id: 101,
      post_title: 'Why does my decay-10 alpha fail the turnover gate?',
      author_id: 7,
      author_username: 'researcher07',
      topic_id: 1,
      topic_name: 'Alpha Ideas & Strategy',
      excerpt: 'Why does my decay-10 alpha fail the turnover gate?',
      body: 'Why does my decay-10 alpha fail the turnover gate?',
      created_at: '2026-10-30T04:00:00Z',
    },
  ],
  total: 1,
  page: 1,
  size: 20,
  pages: 1,
};

export const removedListFixture: RemovedListResponse = {
  items: [],
  total: 0,
  page: 1,
  size: 20,
  pages: 1,
};

export const overviewFixture: OverviewResponse = {
  posts_24h: 14,
  comments_24h: 63,
  posts_7d: 92,
  comments_7d: 418,
  removed_7d: 6,
  latest_posts: queueFixture.items,
  latest_comments: [],
  latest_audit: [],
};

export const overviewStatsFixture = {
  days: 30,
  start: '2026-10-18',
  series: [
    { date: '2026-11-14', posts: 2, comments: 5, removed: 0, requests: 1 },
    { date: '2026-11-15', posts: 3, comments: 4, removed: 1, requests: 0 },
  ],
  current: { posts: 5, comments: 9, removed: 1, requests: 1 },
  previous: { posts: 4, comments: 9, removed: 0, requests: 0 },
  removed_by_reason: [{ reason: 'spam', label: 'Spam', count: 1 }],
  top_topics: [{ id: 1, name: 'Alpha Ideas & Strategy', posts: 5, comments: 9 }],
  open_requests: 3,
  oldest_open_request_id: 12,
  oldest_open_request_hours: 52.4,
};

export const overviewActivityFixture = {
  start: '2026-11-16',
  end: '2026-11-22',
  bucket: 'day',
  items: [
    { start: '2026-11-16', end: '2026-11-16', posts: 2, comments: 3, removed: 0 },
    { start: '2026-11-17', end: '2026-11-17', posts: 0, comments: 1, removed: 1 },
  ],
};

export const adminTopicsFixture: AdminTopicListResponse = {
  items: [
    {
      id: 1,
      name: 'Alpha Ideas & Strategy',
      slug: 'alpha-ideas-and-strategy',
      description: 'Discuss alpha ideas and strategies',
      sort_order: 10,
      post_count: 50,
      created_at: '2026-09-01T00:00:00Z',
      updated_at: '2026-09-01T00:00:00Z',
    },
  ],
};

export const adminCategoriesFixture: AdminCategoryListResponse = {
  items: [
    {
      id: 1,
      name: 'Simulation settings',
      slug: 'simulation-settings',
      description: 'FAQ about simulations',
      parent_id: null,
      sort_order: 10,
      article_count: 8,
      child_count: 0,
    },
  ],
};

export const adminArticlesFixture: AdminArticleListResponse = {
  items: [
    {
      id: 1,
      category_id: 1,
      title: 'How is turnover computed?',
      slug: 'how-is-turnover-computed',
      is_promoted: true,
      sort_order: 10,
      updated_at: '2026-10-30T00:00:00Z',
    },
  ],
};

export const auditListFixture: AuditListResponse = {
  items: [
    {
      id: 1,
      actor_user_id: 2,
      actor_username: 'researcher02',
      actor_kind: 'staff',
      action: 'post.remove',
      target_type: 'post',
      target_id: 101,
      before: { title: 'Test' },
      after: { deleted_at: '2026-10-30T04:00:00Z' },
      reason: 'Spam',
      created_at: '2026-10-30T04:00:00Z',
    },
  ],
  total: 1,
  page: 1,
  size: 50,
  pages: 1,
};

export const adminsHandlers = [
  http.get('*/api/v1/admins/me', () => {
    return HttpResponse.json({ detail: 'Staff access required' }, { status: 403 });
  }),
  http.get('*/api/v1/admins/staff', () => {
    return HttpResponse.json(staffListFixture);
  }),
  http.post('*/api/v1/admins/staff', () => {
    return HttpResponse.json(staffListFixture.items[1], { status: 201 });
  }),
  http.delete('*/api/v1/admins/staff/:userId', () => {
    return new HttpResponse(null, { status: 204 });
  }),
  http.get('*/api/v1/admins/staff/candidates', () => {
    return HttpResponse.json(candidatesFixture);
  }),
  http.get('*/api/v1/admins/moderation/queue', () => {
    return HttpResponse.json(queueFixture);
  }),
  http.get('*/api/v1/admins/moderation/reasons', () => {
    return HttpResponse.json(removalReasonsFixture);
  }),
  http.get('*/api/v1/admins/moderation/removed', () => {
    return HttpResponse.json(removedListFixture);
  }),
  http.post('*/api/v1/admins/moderation/posts/:postId/remove', () => {
    return new HttpResponse(null, { status: 204 });
  }),
  http.post('*/api/v1/admins/moderation/posts/:postId/restore', () => {
    return new HttpResponse(null, { status: 204 });
  }),
  http.post('*/api/v1/admins/moderation/comments/:commentId/remove', () => {
    return new HttpResponse(null, { status: 204 });
  }),
  http.post('*/api/v1/admins/moderation/comments/:commentId/restore', () => {
    return new HttpResponse(null, { status: 204 });
  }),
  http.get('*/api/v1/admins/overview/activity', () => HttpResponse.json(overviewActivityFixture)),
  http.get('*/api/v1/admins/overview/stats', () => HttpResponse.json(overviewStatsFixture)),
  http.get('*/api/v1/admins/overview', () => {
    return HttpResponse.json(overviewFixture);
  }),
  http.get('*/api/v1/admins/topics', () => {
    return HttpResponse.json(adminTopicsFixture);
  }),
  http.post('*/api/v1/admins/topics', () => {
    return HttpResponse.json(adminTopicsFixture.items[0], { status: 201 });
  }),
  http.patch('*/api/v1/admins/topics/:topicId', () => {
    return HttpResponse.json(adminTopicsFixture.items[0]);
  }),
  http.delete('*/api/v1/admins/topics/:topicId', () => {
    return new HttpResponse(null, { status: 204 });
  }),
  http.get('*/api/v1/admins/faq/categories', () => {
    return HttpResponse.json(adminCategoriesFixture);
  }),
  http.post('*/api/v1/admins/faq/categories', () => {
    return HttpResponse.json(adminCategoriesFixture.items[0], { status: 201 });
  }),
  http.patch('*/api/v1/admins/faq/categories/:id', () => {
    return HttpResponse.json(adminCategoriesFixture.items[0]);
  }),
  http.delete('*/api/v1/admins/faq/categories/:id', () => {
    return new HttpResponse(null, { status: 204 });
  }),
  http.get('*/api/v1/admins/faq/articles', () => {
    return HttpResponse.json(adminArticlesFixture);
  }),
  http.post('*/api/v1/admins/faq/articles', () => {
    return HttpResponse.json(
      {
        ...adminArticlesFixture.items[0],
        body: 'Article body',
      },
      { status: 201 },
    );
  }),
  http.get('*/api/v1/admins/faq/articles/:id', () => {
    return HttpResponse.json({
      ...adminArticlesFixture.items[0],
      body: 'Article body',
    });
  }),
  http.patch('*/api/v1/admins/faq/articles/:id', () => {
    return HttpResponse.json({
      ...adminArticlesFixture.items[0],
      body: 'Updated article body',
    });
  }),
  http.delete('*/api/v1/admins/faq/articles/:id', () => {
    return new HttpResponse(null, { status: 204 });
  }),
  http.get('*/api/v1/admins/audit', () => {
    return HttpResponse.json(auditListFixture);
  }),
];
