'use client';

import Link from 'next/link';
import { useState } from 'react';
import { MessageSquare } from 'lucide-react';

import { timeAgo } from '@/app/community/post-list';
import { Button } from '@/components/ui/button';
import { useAllPosts } from '@/lib/api/queries/community';
import { useSiteActivity } from '@/lib/api/queries/community-faq';

const FEATURED_SIZE = 10;

export function FeaturedPosts() {
  const query = useAllPosts({ page: 1, size: FEATURED_SIZE, sort: 'votes' });
  if (!query.data || query.data.items.length === 0) return null;

  return (
    <section className="mt-16">
      <h2 className="mb-4 text-lg font-semibold text-[#333333]">Featured posts</h2>
      <ul className="divide-y divide-[#d8dcde] border-t border-[#d8dcde]">
        {query.data.items.map((post) => (
          <li key={post.id}>
            <Link
              href={`/community/posts/${post.id}-${post.slug}`}
              className="block py-4 text-[15px] text-[#333333] transition-colors hover:text-[#1f73b7]"
            >
              {post.title}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

const ACTIVITY_PREVIEW = 5;

export function RecentActivity() {
  const [showAll, setShowAll] = useState(false);
  const query = useSiteActivity(100);
  if (!query.data) return null;

  const comments = query.data.items.filter((item) => item.kind === 'comment');
  if (comments.length === 0) return null;
  const visible = showAll ? comments : comments.slice(0, ACTIVITY_PREVIEW);

  return (
    <section className="mt-16">
      <h2 className="mb-4 text-lg font-semibold text-[#333333]">Recent activity (Community)</h2>
      <ul className="divide-y divide-[#d8dcde] border-t border-[#d8dcde]">
        {visible.map((item) => (
          <li key={`${item.kind}-${item.item_id}`} className="py-4">
            <div className="text-sm font-medium text-[#333333]">{item.topic_name}</div>
            <div className="mt-1 flex items-center justify-between gap-4">
              <Link
                href={`/community/posts/${item.post_id}`}
                className="truncate text-sm text-[#333333] hover:underline"
              >
                {item.post_title}
              </Link>
              <div className="flex shrink-0 items-center gap-3 text-xs text-[#68737d]">
                <span>Comment added {timeAgo(item.created_at)}</span>
                <span className="flex items-center gap-1 text-[#333333]">
                  <MessageSquare className="h-4 w-4" aria-hidden="true" />
                  {item.post_comment_count}
                </span>
              </div>
            </div>
          </li>
        ))}
      </ul>
      {!showAll && comments.length > ACTIVITY_PREVIEW && (
        <Button
          size="sm"
          className="mt-4 bg-[#00b0ff] text-white hover:bg-[#0096d9]"
          onClick={() => setShowAll(true)}
        >
          See more
        </Button>
      )}
    </section>
  );
}

export function NewPostCallout({ className = 'mt-16 text-center' }: { className?: string }) {
  return (
    <section className={className}>
      <h2 className="mb-4 text-lg font-semibold text-[#333333]">
        Didn&apos;t find what you were looking for?
      </h2>
      <Button asChild className="bg-[#1f73b7] px-6 text-white hover:bg-[#144a75]">
        <Link href="/community/posts/new">New post</Link>
      </Button>
    </section>
  );
}
