'use client';

import { BookOpen, Square } from 'lucide-react';

const SUBMIT_REQUEST_URL = '/community/submit-request';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';

import { RecentActivity } from '@/app/community/community-home-sections';
import { useRecentArticles } from './recent-articles';

import { highlightMatch } from './highlight-match';
import { ErrorState } from '@/components/data/error-state';
import { Skeleton } from '@/components/ui/skeleton';
import { useCommunitySearch } from '@/lib/api/queries/community-search';
import { useFaqCategories, useFaqPromotedArticles } from '@/lib/api/queries/community-faq';
import { useDebouncedValue } from '@/lib/use-debounced-value';

function SearchOverlay({ query, onNavigate }: { query: string; onNavigate: (q: string) => void }) {
  const search = useCommunitySearch({ q: query, size: 5 });
  if (!search.data) return null;
  const { type_counts: counts, items, total } = search.data;

  return (
    <div className="absolute left-0 right-0 top-full z-20 mt-2 rounded-lg border border-[#e9ebed] bg-white text-left shadow-lg">
      <div className="flex gap-4 border-b border-[#e9ebed] px-4 py-2 text-sm text-[#68737d]">
        <span className="font-semibold text-[#333333]">All types ({counts.all})</span>
        <span>Articles ({counts.articles})</span>
        <span>Community ({counts.community})</span>
      </div>
      <ul className="max-h-80 divide-y divide-[#e9ebed] overflow-y-auto">
        {items.length === 0 && (
          <li className="px-4 py-6 text-center text-sm text-[#68737d]">No results for &quot;{query}&quot;.</li>
        )}
        {items.map((item) => (
          <li key={`${item.result_type}-${item.id}`}>
            <Link href={item.href} className="block px-4 py-3 hover:bg-[#f8f9f9]">
              <div className="text-sm font-medium text-[#1f73b7]">{highlightMatch(item.title, query)}</div>
              <div className="mt-1 text-xs text-[#68737d]">{item.breadcrumb}</div>
              <div className="mt-1 text-sm text-[#333333]">{highlightMatch(item.snippet, query)}</div>
            </Link>
          </li>
        ))}
      </ul>
      {total > items.length && (
        <button
          type="button"
          onClick={() => onNavigate(query)}
          className="block w-full border-t border-[#e9ebed] px-4 py-2 text-center text-sm text-[#1f73b7] hover:bg-[#f8f9f9]"
        >
          See all {total} results
        </button>
      )}
    </div>
  );
}

export default function FaqHomePage() {
  const router = useRouter();
  const categoriesQuery = useFaqCategories();
  const promotedQuery = useFaqPromotedArticles();

  const [rawQuery, setRawQuery] = useState('');
  const [overlayOpen, setOverlayOpen] = useState(false);
  const recent = useRecentArticles();
  const debouncedQuery = useDebouncedValue(rawQuery, 250);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function onMouseDown(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOverlayOpen(false);
      }
    }
    document.addEventListener('mousedown', onMouseDown);
    return () => document.removeEventListener('mousedown', onMouseDown);
  }, []);

  function navigateToSearch(q: string) {
    const trimmed = q.trim();
    if (!trimmed) return;
    setOverlayOpen(false);
    router.push(`/community/faq/search?q=${encodeURIComponent(trimmed)}`);
  }

  if (categoriesQuery.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-5xl" />;
  if (categoriesQuery.error) {
    return <ErrorState error={categoriesQuery.error} onRetry={() => categoriesQuery.refetch()} />;
  }
  if (!categoriesQuery.data) return null;

  const categories = categoriesQuery.data.items;
  const soloLast = categories.length % 3 === 1;

  return (
    <div className="bg-white text-[#333333]">
      <section
        className="px-4 pb-40 pt-16 text-center text-white"
        style={{ background: 'linear-gradient(180deg, #000 0%, #0f3554 100%)' }}
      >
        <h1 className="text-4xl font-semibold">What can we help you find?</h1>
        <div ref={containerRef} className="relative mx-auto mt-8 flex max-w-[660px] text-left">
          <input
            type="search"
            placeholder="Search topics, concepts, questions"
            value={rawQuery}
            onChange={(e) => {
              setRawQuery(e.target.value);
              setOverlayOpen(true);
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') navigateToSearch(rawQuery);
            }}
            className="min-w-0 flex-1 rounded-l-md border border-[#d8dcde] bg-white px-4 py-3 text-sm text-[#333333] focus:outline-none"
          />
          <button
            type="button"
            onClick={() => navigateToSearch(rawQuery)}
            className="rounded-r-md bg-[#222] px-6 text-sm font-medium text-white"
          >
            Search
          </button>
          {overlayOpen && debouncedQuery.trim() && (
            <SearchOverlay query={debouncedQuery} onNavigate={navigateToSearch} />
          )}
        </div>
      </section>

      <div className="mx-auto max-w-[1040px] px-4">
        <div className="-mt-16 grid grid-cols-1 gap-6 sm:grid-cols-3">
          {categories.map((category, index) => (
            <Link
              key={category.id}
              href={`/community/faq/categories/${category.id}-${category.slug}`}
              className={`relative flex flex-col items-center rounded-sm border border-[#e9ebed] bg-white px-6 pb-8 pt-12 text-center transition-colors hover:bg-[#f8f9f9] ${
                soloLast && index === categories.length - 1 ? 'sm:col-span-3' : ''
              }`}
            >
              <span className="absolute -top-6 left-1/2 flex h-12 w-12 -translate-x-1/2 items-center justify-center rounded-full bg-black">
                <BookOpen className="h-6 w-6 text-[#02a191]" aria-hidden="true" />
              </span>
              <div className="font-semibold text-[#333333]">{category.name}</div>
              {category.description && (
                <div className="mt-2 text-xs text-[#68737d]">{category.description}</div>
              )}
            </Link>
          ))}
        </div>

        <div className="mt-12 grid grid-cols-1 gap-6 md:grid-cols-2">
          <div className="rounded-sm border border-[#e9ebed] p-6">
            <h2 className="mb-4 text-lg font-semibold text-[#333333]">Promoted articles</h2>
            <ul className="divide-y divide-[#e9ebed]">
              {(promotedQuery.data?.items ?? []).map((article) => (
                <li key={article.id} className="flex items-start gap-3 py-3">
                  <Square className="mt-1 h-2.5 w-2.5 shrink-0 text-[#68737d]" aria-hidden="true" />
                  <Link
                    href={`/community/faq/articles/${article.id}-${article.slug}`}
                    className="text-sm text-[#333333] hover:underline"
                  >
                    {article.title}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-sm border border-[#e9ebed] p-6">
            <h2 className="mb-4 text-lg font-semibold text-[#333333]">Recently viewed articles</h2>
            <ul className="divide-y divide-[#e9ebed]">
              {recent.map((article) => (
                <li key={article.id} className="flex items-start gap-3 py-3">
                  <Square className="mt-1 h-2.5 w-2.5 shrink-0 text-[#68737d]" aria-hidden="true" />
                  <Link
                    href={`/community/faq/articles/${article.id}-${article.slug}`}
                    className="text-sm text-[#333333] hover:underline"
                  >
                    {article.title}
                  </Link>
                </li>
              ))}
              {recent.length === 0 && (
                <li className="py-3 text-sm text-[#68737d]">No articles viewed yet.</li>
              )}
            </ul>
          </div>
        </div>
      </div>

      <section className="mt-16 bg-black px-4 py-12 text-center">
        <div className="flex items-center justify-center gap-3">
          <Link
            href="/community"
            className="min-w-[160px] border border-[#999] bg-[#eee] px-6 py-2 text-sm font-medium text-black hover:bg-white"
          >
            Community
          </Link>
          <a
            href={SUBMIT_REQUEST_URL}
            className="min-w-[160px] border border-[#999] bg-[#eee] px-6 py-2 text-sm font-medium text-black hover:bg-white"
          >
            Submit a request
          </a>
        </div>
      </section>

      <div className="mx-auto max-w-[1040px] px-4 pb-16">
        <RecentActivity />
      </div>
    </div>
  );
}
