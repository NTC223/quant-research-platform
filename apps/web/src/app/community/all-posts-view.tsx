'use client';

import { useState } from 'react';

import { FilterMenu } from '@/app/community/filter-menu';
import { PostList, SORT_LABELS, type SortOption } from '@/app/community/post-list';
import { ErrorState } from '@/components/data/error-state';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { useAllPosts } from '@/lib/api/queries/community';

const PAGE_SIZE = 20;

type StatusFilter = 'all' | 'planned' | 'not_planned' | 'completed' | 'answered' | 'no_status';

const STATUS_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'planned', label: 'Planned' },
  { value: 'not_planned', label: 'Not planned' },
  { value: 'completed', label: 'Completed' },
  { value: 'answered', label: 'Answered' },
  { value: 'no_status', label: 'No status' },
];
const STATUS_LABELS = Object.fromEntries(STATUS_OPTIONS.map((o) => [o.value, o.label])) as Record<StatusFilter, string>;

export function AllPostsView({ titleFilter }: { titleFilter: string }) {
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState<SortOption>('newest');
  const [status, setStatus] = useState<StatusFilter>('all');
  const query = useAllPosts({ page, size: PAGE_SIZE, sort });

  if (query.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-3xl" />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  if (!query.data) return null;

  const needle = titleFilter.trim().toLowerCase();
  const posts = needle
    ? query.data.items.filter((post) => post.title.toLowerCase().includes(needle))
    : query.data.items;

  return (
    <>
      <div className="mb-2 flex items-center gap-4">
        <FilterMenu
          triggerLabel={`Show ${STATUS_LABELS[status].toLowerCase()}`}
          value={status}
          options={STATUS_OPTIONS}
          onChange={setStatus}
        />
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

      <PostList posts={posts} />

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
    </>
  );
}
