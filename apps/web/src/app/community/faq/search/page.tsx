'use client';

import { Suspense, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import Link from 'next/link';

import { highlightMatch } from '@/app/community/faq/highlight-match';
import { CommunityBreadcrumb } from '@/app/community/community-breadcrumb';
import { ErrorState } from '@/components/data/error-state';
import { Skeleton } from '@/components/ui/skeleton';
import { useCommunitySearch } from '@/lib/api/queries/community-search';

type SearchType = 'all' | 'articles' | 'community';

function timeAgo(iso: string): string {
  const diffMs = Date.now() - new Date(iso).getTime();
  const hours = Math.floor(diffMs / (1000 * 60 * 60));
  if (hours < 1) return 'just now';
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`;
  const days = Math.floor(hours / 24);
  return `${days} day${days === 1 ? '' : 's'} ago`;
}

export default function SearchPage() {
  return (
    <Suspense fallback={<Skeleton className="m-8 h-64 w-full max-w-5xl" />}>
      <SearchPageInner />
    </Suspense>
  );
}

function SearchPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const q = searchParams.get('q') ?? '';
  const [type, setType] = useState<SearchType>('all');
  const [topicId, setTopicId] = useState<number | undefined>(undefined);
  const [showAllTopics, setShowAllTopics] = useState(false);

  const search = useCommunitySearch({ q, type, topic_id: topicId, size: 20 });

  if (!q.trim()) {
    return (
      <div>
        <CommunityBreadcrumb
          segments={[{ label: 'WorldQuant BRAIN', href: '/' }, { label: 'Search results' }]}
          right={
            <input
              type="search"
              placeholder="Search"
              defaultValue={q}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  const value = (e.target as HTMLInputElement).value.trim();
                  if (value) router.push(`/community/faq/search?q=${encodeURIComponent(value)}`);
                }
              }}
              className="w-full max-w-xs rounded-md border border-[#d8dcde] bg-white px-3 py-1.5 text-sm text-[#333333]"
            />
          }
        />
        <div className="mx-auto max-w-5xl px-4 py-16 text-center text-sm text-[#68737d]">
          Enter a search term above to see results.
        </div>
      </div>
    );
  }

  function selectType(next: SearchType) {
    setType(next);
    setTopicId(undefined);
  }

  if (search.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-5xl" />;
  if (search.error) return <ErrorState error={search.error} onRetry={() => search.refetch()} />;
  if (!search.data) return null;

  const { type_counts: counts, topic_counts: topicCounts, items, total } = search.data;
  const selectedTopicName = topicCounts.find((t) => t.topic_id === topicId)?.name;
  const visibleTopics = showAllTopics ? topicCounts : topicCounts.slice(0, 5);

  return (
    <div>
      <CommunityBreadcrumb
        segments={[{ label: 'WorldQuant BRAIN', href: '/' }, { label: 'Search results' }]}
        right={
          <input
            type="search"
            placeholder="Search"
            defaultValue={q}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                const value = (e.target as HTMLInputElement).value.trim();
                if (value) router.push(`/community/faq/search?q=${encodeURIComponent(value)}`);
              }
            }}
            className="w-full max-w-xs rounded-md border border-[#d8dcde] bg-white px-3 py-1.5 text-sm text-[#333333]"
          />
        }
      />

      <div className="mx-auto max-w-5xl px-4 py-8">
        <h1 className="mb-6 text-lg text-[#333333]">
          {total} results for &quot;{q}&quot;
          {type === 'community' && ` in ${selectedTopicName ?? 'All Topics'}`}
        </h1>

        <div className="flex flex-col gap-8 sm:flex-row">
          <aside className="w-full shrink-0 sm:w-56">
            <div className="mb-6 rounded-lg border border-[#e9ebed] bg-white p-4">
              <h2 className="mb-2 text-sm font-semibold text-[#333333]">By Type</h2>
              <ul className="text-sm">
                {(['all', 'articles', 'community'] as const).map((t) => (
                  <li key={t}>
                    <button
                      type="button"
                      onClick={() => selectType(t)}
                      className={`block w-full rounded px-2 py-1 text-left ${
                        type === t ? 'bg-[#1f73b7] text-white' : 'text-[#333333] hover:bg-[#f8f9f9]'
                      }`}
                    >
                      {t === 'all' ? `All types (${counts.all})` : t === 'articles' ? `Articles (${counts.articles})` : `Community (${counts.community})`}
                    </button>
                  </li>
                ))}
              </ul>
            </div>

            {type === 'community' && (
              <div className="rounded-lg border border-[#e9ebed] bg-white p-4">
                <h2 className="mb-2 text-sm font-semibold text-[#333333]">By Topic</h2>
                <ul className="text-sm">
                  <li>
                    <button
                      type="button"
                      onClick={() => setTopicId(undefined)}
                      className={`block w-full rounded px-2 py-1 text-left ${
                        topicId === undefined ? 'bg-[#1f73b7] text-white' : 'text-[#333333] hover:bg-[#f8f9f9]'
                      }`}
                    >
                      All Topics ({counts.community})
                    </button>
                  </li>
                  {visibleTopics.map((t) => (
                    <li key={t.topic_id}>
                      <button
                        type="button"
                        onClick={() => setTopicId(t.topic_id)}
                        className={`block w-full rounded px-2 py-1 text-left ${
                          topicId === t.topic_id ? 'bg-[#1f73b7] text-white' : 'text-[#333333] hover:bg-[#f8f9f9]'
                        }`}
                      >
                        {t.name} ({t.count})
                      </button>
                    </li>
                  ))}
                  {!showAllTopics && topicCounts.length > 5 && (
                    <li>
                      <button
                        type="button"
                        onClick={() => setShowAllTopics(true)}
                        className="mt-1 px-2 text-xs text-[#1f73b7] hover:underline"
                      >
                        Show more topics
                      </button>
                    </li>
                  )}
                </ul>
              </div>
            )}
          </aside>

          <div className="min-w-0 flex-1">
            {items.length === 0 && (
              <div className="py-16 text-center text-sm text-[#68737d]">No results for &quot;{q}&quot;.</div>
            )}
            <ul className="divide-y divide-[#e9ebed]">
              {items.map((item) => (
                <li key={`${item.result_type}-${item.id}`} className="py-4">
                  <Link href={item.href} className="text-base font-semibold text-[#1f73b7] hover:underline">
                    {highlightMatch(item.title, q)}
                  </Link>
                  <div className="mt-1 text-xs text-[#68737d]">{item.breadcrumb}</div>
                  <div className="mt-1 text-sm text-[#333333]">{highlightMatch(item.snippet, q)}</div>
                  <div className="mt-1 text-xs text-[#68737d]">
                    {item.author_label} &middot; {timeAgo(item.created_at)}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </div>
  );
}
