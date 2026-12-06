import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';
import { queryKeys, type QueryParams } from '@/lib/query-keys';

function compact<T extends object>(params: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''),
  ) as Partial<T>;
}

export type RemovalReason = components['schemas']['RemovalRequest']['reason'];

export interface RemoveContentPayload {
  kind: 'post' | 'comment';
  id: number;
  reason: RemovalReason;
  note?: string | null;
}

export interface RestoreContentPayload {
  kind: 'post' | 'comment';
  id: number;
}

export interface ModerationQueueParams {
  kind?: 'all' | 'post' | 'comment';
  topic_id?: number | null;
  since?: string | null;
  until?: string | null;
  page?: number;
  size?: number;
}

export interface RemovedContentParams {
  kind?: 'all' | 'post' | 'comment';
  reason?: RemovalReason;
  page?: number;
  size?: number;
}

export interface AuditLogParams {
  actor_user_id?: number | null;
  actor_status?: 'current' | 'former' | null;
  actor_role?: 'moderator' | 'lead' | null;
  action?: string | null;
  since?: string | null;
  until?: string | null;
  page?: number;
  size?: number;
}

export function useAdminMe(options?: { enabled?: boolean; retry?: boolean | number }) {
  return useQuery({
    queryKey: queryKeys.admins.me(),
    queryFn: () => api.GET('/api/v1/admins/me').then(unwrap),
    enabled: options?.enabled,
    retry: options?.retry ?? false,
  });
}

export function useStaff() {
  return useQuery({
    queryKey: queryKeys.admins.staff(),
    queryFn: () => api.GET('/api/v1/admins/staff').then(unwrap),
  });
}

export function useStaffCandidates(q: string) {
  return useQuery({
    queryKey: queryKeys.admins.candidates(q),
    queryFn: () =>
      api.GET('/api/v1/admins/staff/candidates', { params: { query: { q } } }).then(unwrap),
    enabled: typeof q === 'string' && q.trim().length >= 2,
  });
}

export function useGrantModerator() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { user_id: number }) =>
      api.POST('/api/v1/admins/staff', { body }).then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.staff() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.candidatesAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.overview() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useRevokeModerator() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (userId: number) =>
      api
        .DELETE('/api/v1/admins/staff/{user_id}', { params: { path: { user_id: userId } } })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.staff() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.candidatesAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.overview() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useModerationQueue(params: ModerationQueueParams = {}) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.admins.moderationQueue(query as QueryParams),
    queryFn: () =>
      api.GET('/api/v1/admins/moderation/queue', { params: { query } }).then(unwrap),
  });
}

export function useRemovedContent(params: RemovedContentParams = {}) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.admins.removedContent(query as QueryParams),
    queryFn: () =>
      api.GET('/api/v1/admins/moderation/removed', { params: { query } }).then(unwrap),
  });
}

export function useRemovalReasons() {
  return useQuery({
    queryKey: queryKeys.admins.removalReasons(),
    queryFn: () => api.GET('/api/v1/admins/moderation/reasons').then(unwrap),
  });
}

export function useRemoveContent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ kind, id, reason, note }: RemoveContentPayload) => {
      if (kind === 'post') {
        return api
          .POST('/api/v1/admins/moderation/posts/{post_id}/remove', {
            params: { path: { post_id: id } },
            body: { reason, note: note ?? null },
          })
          .then(unwrap);
      }
      return api
        .POST('/api/v1/admins/moderation/comments/{comment_id}/remove', {
          params: { path: { comment_id: id } },
          body: { reason, note: note ?? null },
        })
        .then(unwrap);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.moderationQueueAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.removedContentAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.overview() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.all() });
    },
  });
}

export function useRestoreContent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ kind, id }: RestoreContentPayload) => {
      if (kind === 'post') {
        return api
          .POST('/api/v1/admins/moderation/posts/{post_id}/restore', {
            params: { path: { post_id: id } },
          })
          .then(unwrap);
      }
      return api
        .POST('/api/v1/admins/moderation/comments/{comment_id}/restore', {
          params: { path: { comment_id: id } },
        })
        .then(unwrap);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.moderationQueueAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.removedContentAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.overview() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.all() });
    },
  });
}

export function useAdminTopics() {
  return useQuery({
    queryKey: queryKeys.admins.topics(),
    queryFn: () => api.GET('/api/v1/admins/topics').then(unwrap),
  });
}

export function useCreateTopic() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: components['schemas']['TopicCreate']) =>
      api.POST('/api/v1/admins/topics', { body }).then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.topics() });
      qc.invalidateQueries({ queryKey: queryKeys.community.topics() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useUpdateTopic() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: components['schemas']['TopicUpdate'] }) =>
      api
        .PATCH('/api/v1/admins/topics/{topic_id}', {
          params: { path: { topic_id: id } },
          body,
        })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.topics() });
      qc.invalidateQueries({ queryKey: queryKeys.community.topics() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useDeleteTopic() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (topicId: number) =>
      api
        .DELETE('/api/v1/admins/topics/{topic_id}', {
          params: { path: { topic_id: topicId } },
        })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.topics() });
      qc.invalidateQueries({ queryKey: queryKeys.community.topics() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useFaqCategories() {
  return useQuery({
    queryKey: queryKeys.admins.faqCategories(),
    queryFn: () => api.GET('/api/v1/admins/faq/categories').then(unwrap),
  });
}

export function useCreateFaqCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: components['schemas']['CategoryCreate']) =>
      api.POST('/api/v1/admins/faq/categories', { body }).then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategoryAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqArticleAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqPromotedArticles() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useUpdateFaqCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: components['schemas']['CategoryUpdate'] }) =>
      api
        .PATCH('/api/v1/admins/faq/categories/{id}', {
          params: { path: { id } },
          body,
        })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategoryAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqArticleAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqPromotedArticles() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useDeleteFaqCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api
        .DELETE('/api/v1/admins/faq/categories/{id}', {
          params: { path: { id } },
        })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategoryAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqArticleAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqPromotedArticles() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useFaqArticles(categoryId?: number | null) {
  const query = categoryId ? { category_id: categoryId } : undefined;
  return useQuery({
    queryKey: queryKeys.admins.faqArticles(categoryId),
    queryFn: () => api.GET('/api/v1/admins/faq/articles', { params: { query } }).then(unwrap),
  });
}

export function useFaqArticle(id: number) {
  return useQuery({
    queryKey: queryKeys.admins.faqArticle(id),
    queryFn: () =>
      api.GET('/api/v1/admins/faq/articles/{id}', { params: { path: { id } } }).then(unwrap),
    enabled: !!id,
  });
}

export function useCreateFaqArticle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: components['schemas']['ArticleCreate']) =>
      api.POST('/api/v1/admins/faq/articles', { body }).then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.faqArticlesAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategoryAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqArticleAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqPromotedArticles() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useUpdateFaqArticle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: components['schemas']['ArticleUpdate'] }) =>
      api
        .PATCH('/api/v1/admins/faq/articles/{id}', {
          params: { path: { id } },
          body,
        })
        .then(unwrap),
    onSuccess: (_data, variables) => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.faqArticlesAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.faqArticle(variables.id) });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategoryAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqArticleAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqPromotedArticles() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useDeleteFaqArticle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api
        .DELETE('/api/v1/admins/faq/articles/{id}', {
          params: { path: { id } },
        })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.faqArticlesAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategories() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqCategoryAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqArticleAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.faqPromotedArticles() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function useAuditLog(params: AuditLogParams = {}) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.admins.auditLog(query as QueryParams),
    queryFn: () => api.GET('/api/v1/admins/audit', { params: { query } }).then(unwrap),
  });
}

export function useAdminOverview() {
  return useQuery({
    queryKey: queryKeys.admins.overview(),
    queryFn: () => api.GET('/api/v1/admins/overview').then(unwrap),
  });
}

export interface AdminRequestsParams {
  status?: 'open' | 'awaiting_reply' | 'solved' | '';
  assignee?: 'me' | 'unassigned' | '';
  q?: string;
  page?: number;
  size?: number;
}

export function useAdminRequests(params: AdminRequestsParams = {}) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.admins.requests(query as QueryParams),
    queryFn: () => api.GET('/api/v1/admins/requests', { params: { query: query as never } }).then(unwrap),
  });
}

export function useSetRequestStatus(requestId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (status: 'open' | 'awaiting_reply' | 'solved') =>
      api
        .POST('/api/v1/admins/requests/{request_id}/status', {
          params: { path: { request_id: requestId } },
          body: { status },
        })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.requestsAll() });
      qc.invalidateQueries({ queryKey: queryKeys.requests.all() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export function usePinPost() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ postId, position }: { postId: number; position: 1 | 2 | 3 | null }) =>
      api
        .PUT('/api/v1/admins/moderation/posts/{post_id}/pin', {
          params: { path: { post_id: postId } },
          body: { position },
        })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.moderationQueueAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.topics() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.overview() });
      qc.invalidateQueries({ queryKey: queryKeys.community.all() });
    },
  });
}

function useTopicVisibility(action: 'hide' | 'unhide') {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (topicId: number) =>
      api
        .POST(
          action === 'hide'
            ? '/api/v1/admins/topics/{topic_id}/hide'
            : '/api/v1/admins/topics/{topic_id}/unhide',
          { params: { path: { topic_id: topicId } } },
        )
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.admins.topics() });
      qc.invalidateQueries({ queryKey: queryKeys.community.all() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.auditLogAll() });
    },
  });
}

export const useHideTopic = () => useTopicVisibility('hide');
export const useUnhideTopic = () => useTopicVisibility('unhide');

export function useAdminTopicPosts(topicId: number, page: number, size = 20) {
  return useQuery({
    queryKey: [...queryKeys.admins.topics(), 'posts', topicId, page, size],
    queryFn: () =>
      api
        .GET('/api/v1/admins/topics/{topic_id}/posts', {
          params: { path: { topic_id: topicId }, query: { page, size } },
        })
        .then(unwrap),
    enabled: Number.isFinite(topicId) && topicId > 0,
  });
}

export type OverviewStatsDays = 1 | 7 | 30;

export function useOverviewStats(days: OverviewStatsDays) {
  return useQuery({
    queryKey: [...queryKeys.admins.overview(), 'stats', days],
    queryFn: () =>
      api.GET('/api/v1/admins/overview/stats', { params: { query: { days } } }).then(unwrap),
    placeholderData: (prev) => prev,
  });
}

export function useOverviewActivity(range: { from: string; to: string; bucket: string }) {
  return useQuery({
    queryKey: [...queryKeys.admins.overview(), 'activity', range.from, range.to, range.bucket],
    queryFn: () =>
      api
        .GET('/api/v1/admins/overview/activity', {
          params: { query: { from: range.from, to: range.to, bucket: range.bucket } },
        })
        .then(unwrap),
    placeholderData: (prev) => prev,
  });
}
