'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ThumbsUp } from 'lucide-react';

import { CommunityBreadcrumb } from '@/app/community/community-breadcrumb';
import { COMMUNITY_PORTAL_CLASS } from '@/app/community/community-font';
import { CommunityMarkdown } from '@/app/community/community-markdown';
import { RichTextEditor } from '@/app/community/rich-text-editor';
import { Avatar, timeAgo } from '@/app/community/community-format';
import { FilterMenu } from '@/app/community/filter-menu';
import { NewPostCallout } from '@/app/community/community-home-sections';
import { RemovalNotice } from '@/app/community/removal-notice';
import { CommentComposer } from './comment-composer';
import { CommentMenu } from './comment-menu';
import { ErrorState } from '@/components/data/error-state';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  useCreateComment,
  useDeleteComment,
  useDeletePost,
  usePost,
  usePostComments,
  useUpdateComment,
  useUpdatePost,
  useVoteComment,
  useTopics,
  useVotePost,
} from '@/lib/api/queries/community';
import { useCurrentUser } from '@/lib/use-current-user';
import { useResolvedParams } from '@/lib/use-resolved-params';

const PAGE_SIZE = 20;

type CommentSortOption = 'date' | 'votes';

const COMMENT_SORT_LABELS: Record<CommentSortOption, string> = {
  date: 'Date',
  votes: 'Votes',
};

function VoteButton({
  count,
  voted,
  onClick,
}: {
  count: number;
  voted: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={`Vote (${count})`}
      aria-pressed={voted}
      onClick={onClick}
      className={`flex flex-col items-center gap-1 text-sm ${voted ? 'text-[#1f73b7]' : 'text-[#333333]'}`}
    >
      <ThumbsUp className="h-5 w-5" fill={voted ? 'currentColor' : 'none'} aria-hidden="true" />
      <span>{count}</span>
    </button>
  );
}

const OUTLINE_BTN = 'border-[#d8dcde] bg-white text-[#333333] hover:bg-[#f8f9f9]';
const PRIMARY_BTN = 'bg-[#1f73b7] text-white hover:bg-[#144a75]';
const DESTRUCTIVE_BTN = 'bg-[#cc3340] text-white hover:bg-[#8c232c]';

export default function PostDetailPage({ params }: { params: Promise<{ postSlug: string }> }) {
  const resolved = useResolvedParams(params);
  const postSlug = resolved?.postSlug ?? '';
  const { user: currentUser } = useCurrentUser();
  const router = useRouter();

  const [commentPage, setCommentPage] = useState(1);
  const [commentSort, setCommentSort] = useState<CommentSortOption>('date');

  const postQuery = usePost(postSlug);
  const shouldFetchComments = Boolean(postQuery.data && !postQuery.data.removal);
  const topicsQuery = useTopics();
  const commentsQuery = usePostComments(shouldFetchComments ? postSlug : '', {
    page: commentPage,
    size: PAGE_SIZE,
    sort: commentSort,
    order: 'asc',
  });
  const votePost = useVotePost(postSlug);
  const voteComment = useVoteComment(postSlug);
  const createComment = useCreateComment(postSlug);
  const updatePost = useUpdatePost(postSlug);
  const deletePost = useDeletePost(postSlug);
  const updateComment = useUpdateComment(postSlug);
  const deleteComment = useDeleteComment(postSlug);

  const [editing, setEditing] = useState(false);
  const [editTitle, setEditTitle] = useState('');
  const [editBody, setEditBody] = useState('');
  const [commentBody, setCommentBody] = useState('');
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [editingCommentId, setEditingCommentId] = useState<number | null>(null);
  const [deleteCommentId, setDeleteCommentId] = useState<number | null>(null);
  const [editCommentBody, setEditCommentBody] = useState('');
  const [editUploading, setEditUploading] = useState(false);

  const commentItemCount = commentsQuery.data?.items?.length ?? 0;
  useEffect(() => {
    if (commentItemCount === 0 || typeof window === 'undefined') return;
    const hash = window.location.hash;
    if (!hash.startsWith('#comment-')) return;
    document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'center' });
  }, [commentItemCount]);

  if (!resolved || postQuery.isLoading || (shouldFetchComments && commentsQuery.isLoading))
    return <Skeleton className="m-8 h-64 w-full max-w-3xl" />;
  if (postQuery.error)
    return <ErrorState error={postQuery.error} onRetry={() => postQuery.refetch()} />;
  if (!postQuery.data) return null;

  const post = postQuery.data;
  const canManagePost =
    !!currentUser && currentUser.id === post.author_id;

  const startEdit = () => {
    setEditTitle(post.title);
    setEditBody(post.body);
    setEditing(true);
  };

  const submitEdit = (e: React.FormEvent) => {
    e.preventDefault();
    updatePost.mutate({ title: editTitle, body: editBody }, { onSuccess: () => setEditing(false) });
  };

  const submitComment = (e: React.FormEvent) => {
    e.preventDefault();
    createComment.mutate({ body: commentBody }, { onSuccess: () => setCommentBody('') });
  };

  const topic = topicsQuery.data?.items.find((t) => t.id === post.topic_id);

  return (
    <div>
      <CommunityBreadcrumb
        segments={[
          { label: 'WorldQuant BRAIN', href: '/' },
          { label: 'Community', href: '/community' },
          ...(topic
            ? [{ label: topic.name, href: `/community/topics/${topic.id}-${topic.slug}` }]
            : []),
        ]}
      />

      <div className="mx-auto grid max-w-[1160px] gap-12 px-4 py-10 lg:grid-cols-[1fr_260px]">
        <div className="min-w-0">
          {post.removal ? (
            <RemovalNotice kind="post" removal={post.removal} />
          ) : editing ? (
            <form onSubmit={submitEdit} className="space-y-3">
              <input
                className="w-full rounded-md border border-[#d8dcde] bg-white px-3 py-2 text-sm text-[#333333]"
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
                required
              />
              <textarea
                className="w-full rounded-md border border-[#d8dcde] bg-white px-3 py-2 text-sm text-[#333333]"
                rows={6}
                value={editBody}
                onChange={(e) => setEditBody(e.target.value)}
                required
              />
              <div className="flex gap-2">
                <Button
                  type="submit"
                  size="sm"
                  className={PRIMARY_BTN}
                  disabled={updatePost.isPending}
                >
                  Save
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className={OUTLINE_BTN}
                  onClick={() => setEditing(false)}
                >
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <div className="flex items-start justify-between gap-6">
              <div className="min-w-0 flex-1">
                <div className="mb-4 flex items-start justify-between gap-4">
                  <h1 className="text-3xl font-semibold leading-tight text-[#333333]">{post.title}</h1>
                </div>
                <div className="mb-6 flex items-center gap-2 text-sm text-[#68737d]">
                  <Avatar username={post.author_username} />
                  <span>
                    <Link href={`/community/users/${post.author_username}`} className="hover:underline">
                      {post.author_username}
                    </Link>
                    <span className="mx-1">&middot;</span>
                    {timeAgo(post.created_at)}
                    {post.updated_at !== post.created_at && ' · (edited)'}
                  </span>
                </div>
                <CommunityMarkdown>{post.body}</CommunityMarkdown>
              </div>
              <div className="flex shrink-0 flex-col items-center gap-3 pt-1">
                <VoteButton
                  count={post.vote_count}
                  voted={post.voted_by_me}
                  onClick={() => votePost.mutate(post.voted_by_me)}
                />
                {canManagePost && (
                  <CommentMenu
                    ariaLabel="Post options"
                    showPermalink={false}
                    canManage
                    deleting={deletePost.isPending}
                    onEdit={startEdit}
                    onDelete={() => setConfirmDeleteOpen(true)}
                  />
                )}
              </div>
            </div>
          )}

          {!post.removal && (
            <section className="mt-12">
              <h2 className="text-lg font-semibold text-[#333333]">Comments</h2>
              <div className="mt-1 flex items-center justify-between text-xs text-[#68737d]">
                <span>{post.comment_count} comments</span>
                <FilterMenu
                  triggerLabel={`Sort by ${COMMENT_SORT_LABELS[commentSort].toLowerCase()}`}
                  value={commentSort}
                  options={(Object.keys(COMMENT_SORT_LABELS) as CommentSortOption[]).map((value) => ({
                    value,
                    label: COMMENT_SORT_LABELS[value],
                  }))}
                  onChange={(next) => {
                    setCommentSort(next);
                    setCommentPage(1);
                  }}
                />
              </div>

              {commentsQuery.isLoading && <Skeleton className="h-32 w-full" />}
              {commentsQuery.error && (
                <ErrorState error={commentsQuery.error} onRetry={() => commentsQuery.refetch()} />
              )}
              {commentsQuery.data && (
                <ul>
                  {commentsQuery.data.items.map((comment) => {
                    const canManageComment =
                      !!currentUser && currentUser.id === comment.author_id;

                    return (
                      <li key={comment.id} id={`comment-${comment.id}`} className="flex gap-4 border-t border-[#d8dcde] py-5">
                        <Avatar username={comment.author_username} />
                        <div className="min-w-0 flex-1">
                          <div className="mb-2 text-sm text-[#68737d]">
                            <Link href={`/community/users/${comment.author_username}`} className="hover:underline">
                              {comment.author_username}
                            </Link>
                            <span className="mx-1">&middot;</span>
                            {timeAgo(comment.created_at)}
                            {comment.updated_at !== comment.created_at && ' · (edited)'}
                          </div>
                          {comment.removal ? (
                            <RemovalNotice kind="comment" removal={comment.removal} />
                          ) : (
                            <CommunityMarkdown mentions>{comment.body}</CommunityMarkdown>
                          )}
                        </div>
                        {!comment.removal && (
                          <div className="flex shrink-0 flex-col items-center gap-3">
                            <VoteButton
                              count={comment.vote_count}
                              voted={comment.voted_by_me}
                              onClick={() =>
                                voteComment.mutate({ id: comment.id, voted: comment.voted_by_me })
                              }
                            />
                            <CommentMenu
                              path={`/community/posts/${post.id}-${post.slug}#comment-${comment.id}`}
                              canManage={canManageComment}
                              deleting={deleteComment.isPending}
                              onEdit={() => {
                                setEditingCommentId(comment.id);
                                setEditCommentBody(comment.body);
                              }}
                              onDelete={() => setDeleteCommentId(comment.id)}
                            />
                          </div>
                        )}
                      </li>
                    );
                  })}
                  {commentsQuery.data.items.length === 0 && (
                    <li className="py-8 text-center text-sm text-[#68737d]">No comments yet.</li>
                  )}
                </ul>
              )}

              {commentsQuery.data && (
                <div className="mt-6 flex justify-center gap-2">
                  <Button
                    size="sm"
                    className={PRIMARY_BTN}
                    disabled={commentPage <= 1}
                    onClick={() => setCommentPage((p) => p - 1)}
                  >
                    Previous
                  </Button>
                  <Button
                    size="sm"
                    className={PRIMARY_BTN}
                    disabled={commentPage >= commentsQuery.data.pages}
                    onClick={() => setCommentPage((p) => p + 1)}
                  >
                    Next
                  </Button>
                </div>
              )}

              <CommentComposer
                username={currentUser?.username}
                value={commentBody}
                pending={createComment.isPending}
                onChange={setCommentBody}
                onSubmit={submitComment}
              />
            </section>
          )}
        </div>

        <aside>
          <NewPostCallout className="text-left" />
        </aside>
      </div>

      <Dialog
        open={editingCommentId !== null}
        onOpenChange={(open) => {
          if (!open) setEditingCommentId(null);
        }}
      >
        <DialogContent className={`max-w-2xl bg-white text-[#333333] ${COMMUNITY_PORTAL_CLASS}`}>
          <DialogHeader>
            <DialogTitle className="text-[#333333]">Edit comment</DialogTitle>
          </DialogHeader>
          <RichTextEditor
            value={editCommentBody}
            onChange={setEditCommentBody}
            onUploadingChange={setEditUploading}
            minHeight="120px"
          />
          <div className="flex justify-end gap-2 pt-2">
            <Button
              variant="outline"
              className={OUTLINE_BTN}
              onClick={() => setEditingCommentId(null)}
            >
              Cancel
            </Button>
            <Button
              className={PRIMARY_BTN}
              disabled={updateComment.isPending || editUploading}
              onClick={() => {
                if (editingCommentId === null) return;
                updateComment.mutate(
                  { id: editingCommentId, body: { body: editCommentBody } },
                  { onSuccess: () => setEditingCommentId(null) }
                );
              }}
            >
              Update
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog
        open={deleteCommentId !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteCommentId(null);
        }}
      >
        <DialogContent className={`bg-white text-[#333333] ${COMMUNITY_PORTAL_CLASS}`}>
          <DialogHeader>
            <DialogTitle className="text-[#333333]">Delete this comment?</DialogTitle>
            <DialogDescription className="text-[#68737d]">
              This action cannot be undone.
            </DialogDescription>
          </DialogHeader>

          {deleteComment.error ? <ErrorState error={deleteComment.error} /> : null}

          <div className="flex justify-end gap-2 pt-2">
            <Button
              variant="ghost"
              className="text-[#333333] hover:bg-[#f8f9f9]"
              onClick={() => setDeleteCommentId(null)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              className={DESTRUCTIVE_BTN}
              disabled={deleteComment.isPending}
              onClick={() => {
                if (deleteCommentId === null) return;
                deleteComment.mutate(deleteCommentId, { onSuccess: () => setDeleteCommentId(null) });
              }}
            >
              Delete permanently
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog open={confirmDeleteOpen} onOpenChange={setConfirmDeleteOpen}>
        <DialogContent className={`bg-white text-[#333333] ${COMMUNITY_PORTAL_CLASS}`}>
          <DialogHeader>
            <DialogTitle className="text-[#333333]">
              Delete post &quot;{post.title}&quot;?
            </DialogTitle>
            <DialogDescription className="text-[#68737d]">
              This action cannot be undone.
            </DialogDescription>
          </DialogHeader>

          {deletePost.error ? <ErrorState error={deletePost.error} /> : null}

          <div className="flex justify-end gap-2 pt-2">
            <Button
              variant="ghost"
              className="text-[#333333] hover:bg-[#f8f9f9]"
              onClick={() => setConfirmDeleteOpen(false)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              className={DESTRUCTIVE_BTN}
              disabled={deletePost.isPending}
              onClick={() =>
                deletePost.mutate(undefined, {
                  onSuccess: () => router.push(`/community/topics/${post.topic_id}`),
                })
              }
            >
              Delete permanently
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
