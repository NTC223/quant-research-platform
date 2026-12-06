'use client';

import Link from 'next/link';
import React, { useState } from 'react';

import { timeAgo } from '@/app/community/community-format';
import { ErrorState } from '@/components/data/error-state';
import { Skeleton } from '@/components/ui/skeleton';
import { useAdminTopicPosts, useAdminTopics, usePinPost } from '@/lib/api/queries/admins';
import { useResolvedParams } from '@/lib/use-resolved-params';
import { ExpandableContent } from '../../expandable-content';
import { PageHeader } from '../../page-header';
import { RemoveDialog, type RemoveTarget } from '../../moderation/remove-dialog';

const MAX_PINS = 3;

function PinControl({
  postId,
  current,
  busy,
  onPin,
}: {
  postId: number;
  current: number | null;
  busy: boolean;
  onPin: (postId: number, position: 1 | 2 | 3 | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const choose = (position: 1 | 2 | 3 | null) => {
    setOpen(false);
    onPin(postId, position);
  };
  return (
    <div className="relative inline-block text-left">
      <button
        type="button"
        disabled={busy}
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex items-center rounded border px-2.5 py-1 text-xs font-medium hover:bg-[#f8f9f9] disabled:opacity-50 ${
          current ? 'border-[#00b0ff] bg-[#e3f4fd] text-[#144a75]' : 'border-[#d8dcde] bg-white text-[#333333]'
        }`}
      >
        {current ? `Pinned #${current}` : 'Pin'} ▾
      </button>
      {open && (
        <div className="absolute right-0 z-20 mt-1 w-[170px] rounded border border-[#d8dcde] bg-white py-1 shadow-lg">
          {([1, 2, 3] as const).map((n) => (
            <button
              key={n}
              type="button"
              onClick={() => choose(n)}
              className="block w-full px-3 py-1.5 text-left text-xs hover:bg-[#f8f9f9]"
            >
              Position {n}
              {current === n ? ' (current)' : ''}
            </button>
          ))}
          {current && (
            <button
              type="button"
              onClick={() => choose(null)}
              className="block w-full border-t border-[#e9ebed] px-3 py-1.5 text-left text-xs text-[#cc3340] hover:bg-[#fbe9eb]"
            >
              Unpin
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export default function AdminTopicPostsPage({ params }: { params: Promise<{ id: string }> }) {
  const resolved = useResolvedParams(params);
  const topicId = Number(resolved?.id ?? '');
  const topics = useAdminTopics();
  const topic = topics.data?.items.find((t) => t.id === topicId);
  const [page, setPage] = useState(1);
  const [removeTarget, setRemoveTarget] = useState<RemoveTarget | null>(null);
  const posts = useAdminTopicPosts(topicId, page);
  const pin = usePinPost();

  if (!resolved || topics.isLoading) return <Skeleton className="h-48 w-full" />;
  if (!topic) {
    return <ErrorState error={new Error('Topic not found')} onRetry={() => topics.refetch()} />;
  }

  const items = posts.data?.items ?? [];
  const pinnedCount = items.filter((p) => p.pin_order).length;
  const pinError = pin.error as { detail?: string; message?: string } | null;

  return (
    <div>
      <PageHeader
        title={
          <>
            {topic.name}
            {topic.hidden_at ? (
              <span className="ml-3 rounded-[10px] bg-[#e9ebed] px-2 py-0.5 align-middle text-xs font-semibold text-[#68737d]">
                Hidden from members
              </span>
            ) : null}
          </>
        }
        description={`Pinned posts stay at the top of this topic, in order 1 to ${MAX_PINS} (${pinnedCount}/${MAX_PINS} pinned). Choosing a position that is taken swaps the two posts.`}
        actions={
          <Link
            href="/admins/topics"
            className="rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
          >
            ← All topics
          </Link>
        }
      />
      {pinError && (
        <div className="mb-3 rounded border border-[#e9b6bb] bg-[#fbe9eb] px-3 py-2 text-xs text-[#cc3340]">
          {pinError.detail || pinError.message || 'Could not change the pin.'}
        </div>
      )}

      <div className="rounded border border-[#d8dcde] bg-white">
        {posts.isLoading && <Skeleton className="m-4 h-40" />}
        {posts.error && <ErrorState error={posts.error} onRetry={() => posts.refetch()} />}
        <ul>
          {items.map((post) => (
            <li
              key={post.id}
              className={`flex items-start gap-3 border-b border-[#e9ebed] px-4 py-4 ${
                post.pin_order ? 'bg-[#fffbf0]' : ''
              }`}
            >
              <div className="min-w-0 flex-1">
                <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-[#68737d]">
                  <b className="break-all font-semibold text-[#333333]">{post.author_username}</b>
                  <span>· {timeAgo(post.created_at)}</span>
                  <span>· {post.comment_count} comments · {post.vote_count} votes</span>
                </div>
                <Link
                  href={`/community/posts/${post.id}-${post.slug}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-[15px] font-semibold text-[#1f73b7] hover:underline"
                >
                  {post.title}
                </Link>
                {post.pin_order ? (
                  <span className="ml-2 inline-block rounded-[10px] bg-[#fff3d6] px-2 py-0.5 align-middle text-[11px] font-semibold text-[#7a5200]">
                    Pinned #{post.pin_order}
                  </span>
                ) : null}
                <ExpandableContent text={post.body} lines={5} className="mt-1.5" />
              </div>
              <div className="flex shrink-0 items-start gap-1.5">
                <PinControl
                  postId={post.id}
                  current={post.pin_order ?? null}
                  busy={pin.isPending}
                  onPin={(postId, position) => pin.mutate({ postId, position })}
                />
                <button
                  type="button"
                  onClick={() => setRemoveTarget({ kind: 'post', id: post.id })}
                  className="inline-flex items-center rounded border border-[#e9b6bb] bg-white px-2.5 py-1 text-xs font-medium text-[#cc3340] hover:bg-[#fbe9eb]"
                >
                  Remove
                </button>
              </div>
            </li>
          ))}
          {!posts.isLoading && items.length === 0 && (
            <li className="px-4 py-10 text-center text-xs text-[#68737d]">No posts in this topic yet.</li>
          )}
        </ul>

        {posts.data && posts.data.pages > 1 && (
          <div className="flex items-center justify-between px-4 py-3 text-xs text-[#68737d]">
            <span>
              Page {posts.data.page} of {posts.data.pages}
            </span>
            <div className="flex gap-1.5">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1 font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-45"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={page >= posts.data.pages}
                onClick={() => setPage((p) => p + 1)}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1 font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-45"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      <RemoveDialog
        target={removeTarget}
        open={removeTarget !== null}
        onOpenChange={(open) => {
          if (!open) setRemoveTarget(null);
        }}
      />
    </div>
  );
}
