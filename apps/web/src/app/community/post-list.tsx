import Link from 'next/link';
import { formatDistanceToNow } from 'date-fns';

import type { components } from '@/lib/api/schema';

type PostResponse = components['schemas']['PostResponse'];

export function timeAgo(iso: string): string {
  return formatDistanceToNow(new Date(iso), { addSuffix: true });
}

export function PostList({ posts }: { posts: PostResponse[] }) {
  return (
    <ul className="divide-y divide-[#d8dcde] border-t border-[#d8dcde]">
      {posts.map((post) => (
        <li key={post.id}>
          <Link
            href={`/community/posts/${post.id}-${post.slug}`}
            className="flex items-center gap-4 py-5 transition-colors hover:bg-[#f8f9f9]"
          >
            <div className="min-w-0 flex-1">
              <div className="truncate text-[#1f73b7] hover:underline">
                {post.title}
                {post.pin_order ? (
                  <span className="ml-2 inline-block rounded-[10px] bg-[#fff3d6] px-2 py-0.5 align-middle text-[11px] font-semibold text-[#7a5200]">
                    Pinned
                  </span>
                ) : null}
              </div>
              <div className="mt-1 text-xs text-[#68737d]">
                {post.author_username} &middot; {timeAgo(post.last_activity_at)}
              </div>
            </div>
            <div className="w-24 shrink-0 text-center text-sm">
              <div className="font-medium text-[#333333]">{post.vote_count}</div>
              <div className="text-xs text-[#68737d]">{post.vote_count === 1 ? 'Vote' : 'Votes'}</div>
            </div>
            <div className="w-28 shrink-0 text-center text-sm">
              <div className="font-medium text-[#333333]">{post.comment_count}</div>
              <div className="text-xs text-[#68737d]">
                {post.comment_count === 1 ? 'Comment' : 'Comments'}
              </div>
            </div>
          </Link>
        </li>
      ))}
      {posts.length === 0 && (
        <li className="py-8 text-center text-sm text-[#68737d]">No posts yet.</li>
      )}
    </ul>
  );
}

export const SORT_LABELS = {
  newest: 'Newest post',
  activity: 'Recent activity',
  votes: 'Votes',
  comments: 'Comments',
} as const;

export type SortOption = keyof typeof SORT_LABELS;
