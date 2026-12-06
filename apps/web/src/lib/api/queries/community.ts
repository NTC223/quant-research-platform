import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';
import { queryKeys } from '@/lib/query-keys';

type PostCreate = components['schemas']['PostCreate'];
type PostUpdate = components['schemas']['PostUpdate'];
type CommentCreate = components['schemas']['CommentCreate'];
type CommentUpdate = components['schemas']['CommentUpdate'];

function compact<T extends object>(params: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== ''),
  ) as Partial<T>;
}

export function useTopics() {
  return useQuery({
    queryKey: queryKeys.community.topics(),
    queryFn: () => api.GET('/api/v1/community/topics').then(unwrap),
  });
}

export interface TopicPostsParams {
  page: number;
  size: number;
  sort?: 'newest' | 'activity' | 'votes' | 'comments';
  order?: 'asc' | 'desc';
}

export function useTopicPosts(topicSlug: string, params: TopicPostsParams) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.community.topicPosts(topicSlug, query),
    queryFn: () =>
      api
        .GET('/api/v1/community/topics/{topic_slug}/posts', {
          params: { path: { topic_slug: topicSlug }, query },
        })
        .then(unwrap),
    enabled: !!topicSlug,
  });
}

export function useAllPosts(params: TopicPostsParams) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.community.allPosts(query),
    queryFn: () =>
      api.GET('/api/v1/community/posts', { params: { query } }).then(unwrap),
  });
}

export function useCreatePost(topicSlug: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PostCreate) =>
      api
        .POST('/api/v1/community/topics/{topic_slug}/posts', {
          params: { path: { topic_slug: topicSlug } },
          body,
        })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.community.topicPostsAll(topicSlug) });
      qc.invalidateQueries({ queryKey: queryKeys.community.allPostsAll() });
      qc.invalidateQueries({ queryKey: queryKeys.community.topics() });
    },
  });
}

export function usePost(postSlug: string) {
  return useQuery({
    queryKey: queryKeys.community.post(postSlug),
    queryFn: () =>
      api
        .GET('/api/v1/community/posts/{post_slug}', { params: { path: { post_slug: postSlug } } })
        .then(unwrap),
    enabled: !!postSlug,
  });
}

export function useUpdatePost(postSlug: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PostUpdate) =>
      api
        .PATCH('/api/v1/community/posts/{post_slug}', {
          params: { path: { post_slug: postSlug } },
          body,
        })
        .then(unwrap),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.community.all() }),
  });
}

export function useDeletePost(postSlug: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      api
        .DELETE('/api/v1/community/posts/{post_slug}', { params: { path: { post_slug: postSlug } } })
        .then(unwrap),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.community.all() }),
  });
}

export interface PostCommentsParams {
  page: number;
  size: number;
  sort?: 'date' | 'votes';
  order?: 'asc' | 'desc';
}

export function usePostComments(postSlug: string, params: PostCommentsParams) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.community.comments(postSlug, query),
    queryFn: () =>
      api
        .GET('/api/v1/community/posts/{post_slug}/comments', {
          params: { path: { post_slug: postSlug }, query },
        })
        .then(unwrap),
    enabled: !!postSlug,
  });
}

export function useCreateComment(postSlug: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CommentCreate) =>
      api
        .POST('/api/v1/community/posts/{post_slug}/comments', {
          params: { path: { post_slug: postSlug } },
          body,
        })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.community.commentsAll(postSlug) });
      qc.invalidateQueries({ queryKey: queryKeys.community.post(postSlug) });
    },
  });
}

export function useUpdateComment(postSlug: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: CommentUpdate }) =>
      api
        .PATCH('/api/v1/community/comments/{comment_id}', {
          params: { path: { comment_id: id } },
          body,
        })
        .then(unwrap),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.community.commentsAll(postSlug) }),
  });
}

export function useDeleteComment(postSlug: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api
        .DELETE('/api/v1/community/comments/{comment_id}', { params: { path: { comment_id: id } } })
        .then(unwrap),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.community.commentsAll(postSlug) });
      qc.invalidateQueries({ queryKey: queryKeys.community.post(postSlug) });
    },
  });
}

export function useVotePost(postSlug: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (voted: boolean) =>
      voted
        ? api
            .DELETE('/api/v1/community/posts/{post_slug}/vote', { params: { path: { post_slug: postSlug } } })
            .then(unwrap)
        : api
            .POST('/api/v1/community/posts/{post_slug}/vote', { params: { path: { post_slug: postSlug } } })
            .then(unwrap),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.community.post(postSlug) }),
  });
}

export function useVoteComment(postSlug: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, voted }: { id: number; voted: boolean }) =>
      voted
        ? api
            .DELETE('/api/v1/community/comments/{comment_id}/vote', { params: { path: { comment_id: id } } })
            .then(unwrap)
        : api
            .POST('/api/v1/community/comments/{comment_id}/vote', { params: { path: { comment_id: id } } })
            .then(unwrap),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.community.commentsAll(postSlug) }),
  });
}

export interface UserListParams {
  page: number;
  size: number;
}

export type UserActivityKind = 'post' | 'comment';
export type UserActivitySort = 'recent' | 'newest' | 'votes' | 'comments';

export interface UserActivityParams extends UserListParams {
  kind?: UserActivityKind;
  sort?: UserActivitySort;
}

export function useUserProfile(username: string) {
  return useQuery({
    queryKey: queryKeys.community.userProfile(username),
    queryFn: () =>
      api.GET('/api/v1/community/users/{username}', { params: { path: { username } } }).then(unwrap),
    enabled: !!username,
  });
}

export function useUserActivity(username: string, params: UserActivityParams) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.community.userActivity(username, query),
    queryFn: () =>
      api
        .GET('/api/v1/community/users/{username}/activity', {
          params: { path: { username }, query },
        })
        .then(unwrap),
    enabled: !!username,
  });
}

export function useUserPosts(username: string, params: UserListParams) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.community.userPosts(username, query),
    queryFn: () =>
      api
        .GET('/api/v1/community/users/{username}/posts', {
          params: { path: { username }, query },
        })
        .then(unwrap),
    enabled: !!username,
  });
}

export function useUserComments(username: string, params: UserListParams) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.community.userComments(username, query),
    queryFn: () =>
      api
        .GET('/api/v1/community/users/{username}/comments', {
          params: { path: { username }, query },
        })
        .then(unwrap),
    enabled: !!username,
  });
}

