import { http, HttpResponse } from 'msw';

import type { components } from '@/lib/api/schema';

type TopicListResponse = components['schemas']['TopicListResponse'];
type PostListResponse = components['schemas']['PostListResponse'];
type PostResponse = components['schemas']['PostResponse'];
type CommentListResponse = components['schemas']['CommentListResponse'];
type UserProfileResponse = components['schemas']['UserProfileResponse'];
type ActivityListResponse = components['schemas']['ActivityListResponse'];
type SearchResponse = components['schemas']['SearchResponse'];

export const topicsFixture: TopicListResponse = {
  items: [
    {
      id: 1, slug: 'general-discussion', name: 'General Discussion',
      description: 'Thảo luận chung.', post_count: 2,
      created_at: '2026-09-22T00:00:00Z', updated_at: '2026-09-22T00:00:00Z',
    },
    {
      id: 2, slug: 'vietnam-users-forum', name: 'Vietnam Users Forum',
      description: 'Khu vực Việt Nam.', post_count: 0,
      created_at: '2026-09-22T00:00:00Z', updated_at: '2026-09-22T00:00:00Z',
    },
  ],
};

export const postFixture: PostResponse = {
  id: 10, topic_id: 1, author_id: 7, author_username: 'cong',
  title: 'Bài test', slug: 'bai-test', body: 'nội dung test',
  comment_count: 1, vote_count: 3, voted_by_me: false,
  created_at: '2026-09-22T00:00:00Z', updated_at: '2026-09-22T00:00:00Z',
  last_activity_at: '2026-09-22T00:00:00Z',
};

export const postsFixture: PostListResponse = {
  items: [postFixture], total: 1, page: 1, size: 20, pages: 1,
};

export const commentsFixture: CommentListResponse = {
  items: [
    {
      id: 100, post_id: 10, author_id: 8, author_username: 'anh',
      body: '@cong bình luận thử', vote_count: 1, voted_by_me: false,
      created_at: '2026-09-22T00:00:00Z', updated_at: '2026-09-22T00:00:00Z',
    },
  ],
  total: 1, page: 1, size: 20, pages: 1,
};

export const userProfileFixture: UserProfileResponse = {
  username: 'cong', full_name: 'Cong Nguyen',
  member_since: '2026-01-01T00:00:00Z', last_activity_at: '2026-09-20T00:00:00Z',
  post_count: 3, comment_count: 1, vote_count: 2,
};

export const userActivityFixture: ActivityListResponse = {
  items: [
    {
      kind: 'comment', item_id: 100, post_id: 10, post_title: 'Bài test',
      topic_id: 1, topic_name: 'General Discussion', vote_count: 1, post_comment_count: 3,
      body_excerpt: 'nội dung bình luận', created_at: '2026-09-22T01:00:00Z',
      updated_at: '2026-09-22T01:00:00Z',
    },
  ],
  total: 1, page: 1, size: 20, pages: 1,
};

export const userPostsFixture: PostListResponse = {
  items: [postFixture], total: 1, page: 1, size: 20, pages: 1,
};

export const userCommentsFixture: CommentListResponse = {
  items: [commentsFixture.items[0]], total: 1, page: 1, size: 20, pages: 1,
};

export const faqCategoriesFixture = {
  items: [
    { id: 1, slug: 'wq-challenge-country', name: 'WQ Challenge Country', description: null, article_count: 7 },
    { id: 2, slug: 'iqc-2026', name: 'IQC 2026', description: 'Updates and FAQs regarding the International Quant Championship 2026', article_count: 0 },
    { id: 3, slug: 'general-faqs', name: 'General FAQs', description: null, article_count: 0 },
    { id: 4, slug: 'research-faqs', name: 'Research FAQs', description: null, article_count: 0 },
    { id: 5, slug: 'getting-started-for-users', name: 'Getting Started for Users', description: null, article_count: 0 },
    { id: 6, slug: 'process-to-become-a-brain-consultant', name: 'Process to become a BRAIN consultant', description: 'Detailed walkthrough of the process to become a BRAIN consultant. Covers forms, documents, agreement etc.', article_count: 0 },
    { id: 7, slug: 'glossary', name: 'Glossary', description: null, article_count: 0 },
  ],
};

export const faqCategoryDetailFixture = {
  id: 1,
  slug: 'wq-challenge-country',
  name: 'WQ Challenge Country',
  description: null,
  parent: null,
  sections: [],
  articles: [
    { id: 10, slug: 'what-is-challenge-country-leaderboard', title: 'What is Challenge-Country Leaderboard?' },
    { id: 11, slug: 'does-my-historical-activity-count-toward-my-ranking', title: 'Does my historical activity count toward my ranking?' },
  ],
};

export const faqArticleDetailFixture = {
  id: 10,
  slug: 'what-is-challenge-country-leaderboard',
  title: 'What is Challenge-Country Leaderboard?',
  body: 'Challenge-Country leaderboard is Stage 2 of the WQ Challenge.\n\n| Factor | What it measures |\n|---|---|\n| **Test** | table cell |',
  author_label: 'NL41370',
  read_minutes: 1,
  published_at: '2026-07-24T00:00:00Z',
  helpful_count: 45,
  total_feedback_count: 45,
  category: { id: 1, slug: 'wq-challenge-country', name: 'WQ Challenge Country' },
  related_articles: [
    { id: 11, slug: 'does-my-historical-activity-count-toward-my-ranking', title: 'Does my historical activity count toward my ranking?' },
  ],
};

export const faqPromotedArticlesFixture = {
  items: [
    { id: 10, slug: 'what-is-challenge-country-leaderboard', title: 'What is Challenge-Country Leaderboard?', category_slug: 'wq-challenge-country' },
  ],
};

export const siteActivityFixture = {
  items: [
    {
      kind: 'comment', item_id: 1, post_id: 1, post_title: 'Bai test site activity',
      topic_id: 1, topic_name: 'General Discussion', author_username: 'cong',
      vote_count: 0, post_comment_count: 3, created_at: '2026-09-22T00:00:00Z', updated_at: '2026-09-22T00:00:00Z',
      body_excerpt: 'noi dung',
    },
  ],
};

export const searchFixture: SearchResponse = {
  query: 'hello',
  type_counts: { all: 2, articles: 1, community: 1 },
  topic_counts: [
    { topic_id: 1, topic_slug: 'general-discussion', name: 'General Discussion', count: 1 },
  ],
  items: [
    {
      result_type: 'post' as const,
      id: 5, slug: 'hello-im-stuck', title: 'Hello, I\'m stuck',
      snippet: 'I am a beginner and I have spent over one week iterating...',
      breadcrumb: 'WorldQuant BRAIN > Community > General Discussion',
      author_label: 'cong', created_at: '2026-09-20T00:00:00Z',
      href: '/community/posts/5-hello-im-stuck',
    },
    {
      result_type: 'article' as const,
      id: 10, slug: 'what-is-challenge-country-leaderboard', title: 'What is Challenge-Country Leaderboard?',
      snippet: 'Challenge-Country leaderboard is Stage 2 of the WQ Challenge...',
      breadcrumb: 'WorldQuant BRAIN > FAQ > WQ Challenge Country',
      author_label: 'NL41370', created_at: '2026-07-24T00:00:00Z',
      href: '/community/faq/articles/10-what-is-challenge-country-leaderboard',
    },
  ],
  total: 2, page: 1, size: 20, pages: 1,
};

export const communityHandlers = [
  http.get('*/api/v1/community/topics', () => HttpResponse.json(topicsFixture)),
  http.get('*/api/v1/community/topics/:topicSlug/posts', () => HttpResponse.json(postsFixture)),
  http.post('*/api/v1/community/topics/:topicSlug/posts', () => HttpResponse.json(postFixture, { status: 201 })),
  http.get('*/api/v1/community/posts/:postSlug', () => HttpResponse.json(postFixture)),
  http.patch('*/api/v1/community/posts/:postSlug', async ({ request }) => {
    const body = (await request.json()) as Record<string, unknown>;
    return HttpResponse.json({ ...postFixture, ...body });
  }),
  http.delete('*/api/v1/community/posts/:postSlug', () => new HttpResponse(null, { status: 204 })),
  http.get('*/api/v1/community/posts/:postSlug/comments', () => HttpResponse.json(commentsFixture)),
  http.post('*/api/v1/community/posts/:postSlug/comments', () =>
    HttpResponse.json(commentsFixture.items[0], { status: 201 })),
  http.patch('*/api/v1/community/comments/:id', async ({ request }) => {
    const body = (await request.json()) as Record<string, unknown>;
    return HttpResponse.json({ ...commentsFixture.items[0], ...body });
  }),
  http.delete('*/api/v1/community/comments/:id', () => new HttpResponse(null, { status: 204 })),
  http.post('*/api/v1/community/posts/:postSlug/vote', () =>
    HttpResponse.json({ vote_count: 4, voted_by_me: true })),
  http.delete('*/api/v1/community/posts/:postSlug/vote', () =>
    HttpResponse.json({ vote_count: 3, voted_by_me: false })),
  http.post('*/api/v1/community/comments/:id/vote', () =>
    HttpResponse.json({ vote_count: 2, voted_by_me: true })),
  http.delete('*/api/v1/community/comments/:id/vote', () =>
    HttpResponse.json({ vote_count: 1, voted_by_me: false })),
  http.get('*/api/v1/community/users/:username', () => HttpResponse.json(userProfileFixture)),
  http.get('*/api/v1/community/users/:username/activity', () => HttpResponse.json(userActivityFixture)),
  http.get('*/api/v1/community/users/:username/posts', () => HttpResponse.json(userPostsFixture)),
  http.get('*/api/v1/community/users/:username/comments', () => HttpResponse.json(userCommentsFixture)),
  http.get('*/api/v1/community/faq/categories', () => HttpResponse.json(faqCategoriesFixture)),
  http.get('*/api/v1/community/faq/categories/:categorySlug', () => HttpResponse.json(faqCategoryDetailFixture)),
  http.get('*/api/v1/community/faq/articles/:articleSlug', () => HttpResponse.json(faqArticleDetailFixture)),
  http.get('*/api/v1/community/faq/promoted-articles', () => HttpResponse.json(faqPromotedArticlesFixture)),
  http.get('*/api/v1/community/activity', () => HttpResponse.json(siteActivityFixture)),
  http.get('*/api/v1/community/search', () => HttpResponse.json(searchFixture)),
];

