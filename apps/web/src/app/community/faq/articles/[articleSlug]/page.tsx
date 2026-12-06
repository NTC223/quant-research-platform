'use client';

import Link from 'next/link';
import { Square } from 'lucide-react';
import { useEffect, useState } from 'react';

import { CommunityBreadcrumb } from '@/app/community/community-breadcrumb';
import { CommunityMarkdown } from '@/app/community/community-markdown';
import { recordRecentArticle, useRecentArticles } from '@/app/community/faq/recent-articles';
import { ErrorState } from '@/components/data/error-state';
import { Skeleton } from '@/components/ui/skeleton';
import { useFaqArticle, useFaqCategory } from '@/lib/api/queries/community-faq';
import { useResolvedParams } from '@/lib/use-resolved-params';

const SUBMIT_REQUEST_URL = '/community/submit-request';

const SIDEBAR_PREVIEW = 10;

function ArticlesInSection({ categoryKey, currentId }: { categoryKey: string; currentId: number }) {
  const query = useFaqCategory(categoryKey);
  const [showAll, setShowAll] = useState(false);
  if (!query.data) return null;
  const articles = showAll ? query.data.articles : query.data.articles.slice(0, SIDEBAR_PREVIEW);
  return (
    <aside className="lg:sticky lg:top-6 lg:self-start">
      <h2 className="mb-3 text-sm font-semibold text-[#333333]">Articles in this section</h2>
      <ul className="space-y-2">
        {articles.map((article) => {
          const current = article.id === currentId;
          return (
            <li key={article.id}>
              <Link
                href={`/community/faq/articles/${article.id}-${article.slug}`}
                className={`block rounded-sm px-3 py-3 text-sm leading-snug ${
                  current ? 'bg-[#00b0ff] text-white' : 'bg-[#efefef] text-[#333333] hover:bg-[#e4e4e4]'
                }`}
              >
                {article.title}
              </Link>
            </li>
          );
        })}
      </ul>
      {!showAll && query.data.articles.length > SIDEBAR_PREVIEW && (
        <button
          type="button"
          onClick={() => setShowAll(true)}
          className="mt-3 text-sm text-[#1f73b7] hover:underline"
        >
          See more
        </button>
      )}
    </aside>
  );
}

export default function FaqArticlePage({ params }: { params: Promise<{ articleSlug: string }> }) {
  const resolved = useResolvedParams(params);
  const articleSlug = resolved?.articleSlug ?? '';
  const query = useFaqArticle(articleSlug);
  const recentAll = useRecentArticles();
  const currentId = query.data?.id;
  const recent = recentAll.filter((a) => a.id !== currentId);

  useEffect(() => {
    if (!query.data) return;
    recordRecentArticle({ id: query.data.id, slug: query.data.slug, title: query.data.title });
  }, [query.data]);

  if (!resolved || query.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-3xl" />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  if (!query.data) return null;

  const article = query.data;
  const categoryKey = `${article.category.id}-${article.category.slug}`;

  return (
    <div>
      <CommunityBreadcrumb
        segments={[
          { label: 'WorldQuant BRAIN', href: '/' },
          ...(article.parent
            ? [
                {
                  label: article.parent.name,
                  href: `/community/faq/categories/${article.parent.id}-${article.parent.slug}`,
                },
                { label: article.category.name, href: `/community/faq/categories/${categoryKey}` },
              ]
            : [
                { label: article.category.name, href: `/community/faq/categories/${categoryKey}` },
                { label: 'Overview' },
              ]),
        ]}
      />

      <div className="mx-auto grid max-w-[1040px] gap-10 px-4 py-10 lg:grid-cols-[220px_1fr]">
        <ArticlesInSection categoryKey={categoryKey} currentId={article.id} />

        <article className="min-w-0">
          <h1 className="mb-3 text-3xl font-semibold text-[#333333]">{article.title}</h1>
          <div className="mb-8 text-sm text-[#68737d]">
            <span className="text-[#1f73b7]">{article.author_label}</span>
            {' · '}
            {article.read_minutes} minute read
          </div>

          <CommunityMarkdown>{article.body}</CommunityMarkdown>

          <div className="mt-10 border-t border-[#d8dcde] pt-8 text-center">
            <div className="mb-3 text-sm font-semibold text-[#333333]">Was this article helpful?</div>
            <button
              type="button"
              className="rounded-sm bg-[#00b0ff] px-6 py-1.5 text-sm text-white hover:bg-[#0096d9]"
            >
              Yes
            </button>
            <div className="mt-2 text-xs text-[#68737d]">
              {article.helpful_count} out of {article.total_feedback_count} found this helpful
            </div>
            <div className="mt-6 text-sm text-[#68737d]">
              Have more questions?{' '}
              <a href={SUBMIT_REQUEST_URL} className="text-[#1f73b7] hover:underline">
                Submit a request
              </a>
            </div>
          </div>

          <div className="mt-10 grid gap-8 border-t border-[#d8dcde] pt-8 md:grid-cols-2">
            <section>
              <h2 className="mb-3 text-lg font-semibold text-[#333333]">Recently viewed articles</h2>
              <ul className="space-y-3">
                {recent.map((item) => (
                  <li key={item.id} className="flex items-start gap-2">
                    <Square className="mt-1.5 h-2.5 w-2.5 shrink-0 text-[#68737d]" aria-hidden="true" />
                    <Link href={`/community/faq/articles/${item.id}-${item.slug}`} className="text-sm text-[#333333] hover:underline">
                      {item.title}
                    </Link>
                  </li>
                ))}
                {recent.length === 0 && <li className="text-sm text-[#68737d]">No articles viewed yet.</li>}
              </ul>
            </section>
            <section>
              <h2 className="mb-3 text-lg font-semibold text-[#333333]">Related articles</h2>
              <ul className="space-y-3">
                {article.related_articles.map((related) => (
                  <li key={related.id} className="flex items-start gap-2">
                    <Square className="mt-1.5 h-2.5 w-2.5 shrink-0 text-[#68737d]" aria-hidden="true" />
                    <Link href={`/community/faq/articles/${related.id}-${related.slug}`} className="text-sm text-[#333333] hover:underline">
                      {related.title}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          </div>

          <div className="mt-10 border-t border-[#d8dcde] pt-8">
            <h2 className="mb-2 text-lg font-semibold text-[#333333]">Comments</h2>
            <div className="text-sm text-[#68737d]">0 comments</div>
            <div className="mt-2 text-xs text-[#68737d]">Article is closed for comments.</div>
          </div>
        </article>
      </div>
    </div>
  );
}
