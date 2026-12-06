export type QueryParams = Record<string, unknown>;

export const queryKeys = {
  currentUser: () => ['current-user'] as const,

  profile: {
    all: () => ['profile'] as const,
    me: () => ['profile', 'me'] as const,
    performance: (params: QueryParams) => ['profile', 'performance', params] as const,
  },

  alphas: {
    all: () => ['alphas'] as const,
    list: (params: QueryParams) => ['alphas', 'list', params] as const,
    detail: (id: number) => ['alphas', 'detail', id] as const,
  },

  leaderboard: {
    all: () => ['leaderboard'] as const,
    list: (params: QueryParams) => ['leaderboard', 'list', params] as const,
    rankHistory: (alphaId: number, params: QueryParams) =>
      ['leaderboard', 'rank-history', alphaId, params] as const,
  },

  simulations: {
    all: () => ['simulations'] as const,
    list: (params: QueryParams) => ['simulations', 'list', params] as const,
    detail: (id: number) => ['simulations', 'detail', id] as const,
    status: (id: number) => ['simulations', 'status', id] as const,
    result: (id: number) => ['simulations', 'result', id] as const,
    selfCorrelation: (id: number) => ['simulations', 'self-correlation', id] as const,
  },

  submission: {
    all: () => ['submission'] as const,
    detail: (alphaId: number) => ['submission', 'detail', alphaId] as const,
  },

  challenge: {
    all: () => ['challenge'] as const,
    me: (params?: QueryParams) =>
      params ? (['challenge', 'me', params] as const) : (['challenge', 'me'] as const),
    leaderboard: (params?: QueryParams | number, offset?: number) => {
      if (typeof params === 'number') {
        return ['challenge', 'leaderboard', { limit: params, offset: offset ?? 0 }] as const;
      }
      return ['challenge', 'leaderboard', params] as const;
    },
  },

  catalog: () => ['catalog'] as const,

  dataFields: () => ['data', 'fields'] as const,

  community: {
    all: () => ['community'] as const,
    topics: () => ['community', 'topics'] as const,
    topicPostsAll: (topicSlug: string) => ['community', 'topic-posts', topicSlug] as const,
    topicPosts: (topicSlug: string, params: QueryParams) =>
      ['community', 'topic-posts', topicSlug, params] as const,
    allPostsAll: () => ['community', 'all-posts'] as const,
    allPosts: (params: QueryParams) => ['community', 'all-posts', params] as const,
    post: (postSlug: string) => ['community', 'post', postSlug] as const,
    commentsAll: (postSlug: string) => ['community', 'comments', postSlug] as const,
    comments: (postSlug: string, params: QueryParams) =>
      ['community', 'comments', postSlug, params] as const,
    userProfile: (username: string) => ['community', 'user-profile', username] as const,
    userActivityAll: (username: string) => ['community', 'user-activity', username] as const,
    userActivity: (username: string, params: QueryParams) =>
      ['community', 'user-activity', username, params] as const,
    userPostsAll: (username: string) => ['community', 'user-posts', username] as const,
    userPosts: (username: string, params: QueryParams) =>
      ['community', 'user-posts', username, params] as const,
    userCommentsAll: (username: string) => ['community', 'user-comments', username] as const,
    userComments: (username: string, params: QueryParams) =>
      ['community', 'user-comments', username, params] as const,
    faqCategories: () => ['community', 'faq-categories'] as const,
    faqCategoryAll: () => ['community', 'faq-category'] as const,
    faqCategory: (categorySlug: string) => ['community', 'faq-category', categorySlug] as const,
    faqArticleAll: () => ['community', 'faq-article'] as const,
    faqArticle: (articleSlug: string) => ['community', 'faq-article', articleSlug] as const,
    faqPromotedArticles: () => ['community', 'faq-promoted-articles'] as const,
    siteActivity: (limit?: number) => ['community', 'site-activity', limit] as const,
    search: (params: QueryParams) => ['community', 'search', params] as const,
  },

  requests: {
    all: () => ['requests'] as const,
    list: (params: QueryParams) => ['requests', 'list', params] as const,
    detail: (id: number) => ['requests', 'detail', id] as const,
  },

  admins: {
    all: () => ['admins'] as const,
    me: () => ['admins', 'me'] as const,
    staff: () => ['admins', 'staff'] as const,
    candidatesAll: () => ['admins', 'staff-candidates'] as const,
    candidates: (q: string) => ['admins', 'staff-candidates', q] as const,
    moderationQueueAll: () => ['admins', 'moderation-queue'] as const,
    moderationQueue: (params: QueryParams) => ['admins', 'moderation-queue', params] as const,
    removedContentAll: () => ['admins', 'removed-content'] as const,
    removedContent: (params: QueryParams) => ['admins', 'removed-content', params] as const,
    removalReasons: () => ['admins', 'removal-reasons'] as const,
    topics: () => ['admins', 'topics'] as const,
    faqCategories: () => ['admins', 'faq-categories'] as const,
    faqArticlesAll: () => ['admins', 'faq-articles'] as const,
    faqArticles: (categoryId?: number | null) => ['admins', 'faq-articles', categoryId] as const,
    faqArticle: (id: number) => ['admins', 'faq-article', id] as const,
    auditLogAll: () => ['admins', 'audit-log'] as const,
    auditLog: (params: QueryParams) => ['admins', 'audit-log', params] as const,
    overview: () => ['admins', 'overview'] as const,
    requestsAll: () => ['admins', 'requests'] as const,
    requests: (params: QueryParams) => ['admins', 'requests', params] as const,
  },
};
