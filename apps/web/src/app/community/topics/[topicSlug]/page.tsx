'use client';

import { useState } from 'react';
import Link from 'next/link';

import { CommunityBreadcrumb } from '@/app/community/community-breadcrumb';
import { FilterMenu } from '@/app/community/filter-menu';
import { PostList, SORT_LABELS, type SortOption } from '@/app/community/post-list';
import { ErrorState } from '@/components/data/error-state';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { useTopicPosts, useTopics } from '@/lib/api/queries/community';
import { useResolvedParams } from '@/lib/use-resolved-params';

const PAGE_SIZE = 20;

export default function TopicPostsPage({ params }: { params: Promise<{ topicSlug: string }> }) {
  const resolved = useResolvedParams(params);
  const topicSlug = resolved?.topicSlug ?? '';
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState<SortOption>('newest');

  const query = useTopicPosts(topicSlug, { page, size: PAGE_SIZE, sort });
  const topicsQuery = useTopics();
  const topic = topicsQuery.data?.items.find(
    (t) => topicSlug === String(t.id) || topicSlug.startsWith(`${t.id}-`)
  );

  if (!resolved || query.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-3xl" />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  if (!query.data) return null;

  return (
    <div>
      <CommunityBreadcrumb
        segments={[
          { label: 'WorldQuant BRAIN', href: '/' },
          { label: 'Community', href: '/community' },
          { label: topic?.name ?? 'Topic' },
        ]}
      />

      <div className="mx-auto max-w-[1160px] px-4 py-10">
        <div className="mb-2 flex items-start justify-between gap-4">
          <h1 className="text-3xl font-semibold text-[#333333]">{topic?.name ?? 'Topic'}</h1>
          <Button asChild size="sm" className="shrink-0 bg-[#1f73b7] text-white hover:bg-[#144a75]">
            <Link href={`/community/posts/new?topic=${topic?.slug ?? ''}`}>New post</Link>
          </Button>
        </div>
        {topic?.description && (
          <p className="mb-8 text-[15px] italic text-[#68737d]">{topic.description}</p>
        )}

        <div className="mb-2 flex items-center gap-4">
          <FilterMenu
            triggerLabel={`Sort by ${SORT_LABELS[sort].toLowerCase()}`}
            value={sort}
            options={(Object.keys(SORT_LABELS) as SortOption[]).map((value) => ({
              value,
              label: SORT_LABELS[value],
            }))}
            onChange={(next) => {
              setSort(next);
              setPage(1);
            }}
          />
        </div>

        <PostList posts={query.data.items} />

        <div className="mt-4 flex items-center justify-between text-sm">
          <Button
            variant="outline"
            size="sm"
            className="border-[#d8dcde] bg-white text-[#333333] hover:bg-[#f8f9f9]"
            disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}
          >
            Previous
          </Button>
          <span className="text-[#68737d]">
            Page {query.data.page} of {query.data.pages}
          </span>
          <Button
            variant="outline"
            size="sm"
            className="border-[#d8dcde] bg-white text-[#333333] hover:bg-[#f8f9f9]"
            disabled={page >= query.data.pages}
            onClick={() => setPage((p) => p + 1)}
          >
            Next
          </Button>
        </div>
      </div>
    </div>
  );
}
