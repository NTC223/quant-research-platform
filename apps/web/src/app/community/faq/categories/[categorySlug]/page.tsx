'use client';

import Link from 'next/link';
import { Square } from 'lucide-react';
import { useState } from 'react';

import { CommunityBreadcrumb, type BreadcrumbSegment } from '@/app/community/community-breadcrumb';
import { ErrorState } from '@/components/data/error-state';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import type { components } from '@/lib/api/schema';
import { useFaqCategory } from '@/lib/api/queries/community-faq';
import { useResolvedParams } from '@/lib/use-resolved-params';

type ArticleSummary = components['schemas']['HelpArticleSummary'];

const PREVIEW_COUNT = 6;

function ArticleList({ articles }: { articles: ArticleSummary[] }) {
  return (
    <ul className="border-t border-[#d8dcde]">
      {articles.map((article) => (
        <li key={article.id} className="border-b border-[#d8dcde]">
          <Link
            href={`/community/faq/articles/${article.id}-${article.slug}`}
            className="flex items-start gap-3 py-4 text-[15px] text-[#333333] hover:underline"
          >
            <Square className="mt-1.5 h-2.5 w-2.5 shrink-0 text-[#68737d]" aria-hidden="true" />
            {article.title}
          </Link>
        </li>
      ))}
    </ul>
  );
}

function SectionBlock({
  id,
  slug,
  name,
  articles,
}: {
  id: number;
  slug: string;
  name: string;
  articles: ArticleSummary[];
}) {
  const preview = articles.slice(0, PREVIEW_COUNT);
  return (
    <section>
      <h2 className="mb-2 text-base font-semibold text-[#333333]">{name}</h2>
      <ArticleList articles={preview} />
      {articles.length > PREVIEW_COUNT && (
        <Button asChild size="sm" className="mt-6 bg-[#00b0ff] text-white hover:bg-[#0096d9]">
          <Link href={`/community/faq/categories/${id}-${slug}`}>See all {articles.length} articles</Link>
        </Button>
      )}
    </section>
  );
}

export default function FaqCategoryPage({ params }: { params: Promise<{ categorySlug: string }> }) {
  const resolved = useResolvedParams(params);
  const categorySlug = resolved?.categorySlug ?? '';
  const query = useFaqCategory(categorySlug);
  const [showAll, setShowAll] = useState(false);

  if (!resolved || query.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-3xl" />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  if (!query.data) return null;

  const category = query.data;
  const parent = category.parent;
  const segments: BreadcrumbSegment[] = [
    { label: 'WorldQuant BRAIN', href: '/' },
    ...(parent ? [{ label: parent.name, href: `/community/faq/categories/${parent.id}-${parent.slug}` }] : []),
    { label: category.name },
  ];

  if (category.sections.length > 0) {
    return (
      <div>
        <CommunityBreadcrumb segments={segments} />
        <div className="mx-auto max-w-[1040px] px-4 py-10">
          <h1 className="mb-10 text-3xl font-semibold text-[#333333]">{category.name}</h1>
          <div className="grid gap-x-16 gap-y-14 md:grid-cols-2">
            {category.sections.map((section) => (
              <SectionBlock
                key={section.id}
                id={section.id}
                slug={section.slug}
                name={section.name}
                articles={section.articles}
              />
            ))}
          </div>
        </div>
      </div>
    );
  }

  const total = category.articles.length;
  const visible = showAll ? category.articles : category.articles.slice(0, PREVIEW_COUNT);

  return (
    <div>
      <CommunityBreadcrumb segments={segments} />

      <div className="mx-auto max-w-[1040px] px-4 py-10">
        <h1 className="mb-8 text-3xl font-semibold text-[#333333]">{category.name}</h1>
        {!parent && <h2 className="mb-2 text-lg font-semibold text-[#333333]">Overview</h2>}
        <ArticleList articles={visible} />
        {total === 0 && <div className="py-8 text-center text-sm text-[#68737d]">No articles yet.</div>}
        {!showAll && total > PREVIEW_COUNT && (
          <Button
            size="sm"
            className="mt-6 bg-[#00b0ff] text-white hover:bg-[#0096d9]"
            onClick={() => setShowAll(true)}
          >
            See all {total} articles
          </Button>
        )}
      </div>
    </div>
  );
}
