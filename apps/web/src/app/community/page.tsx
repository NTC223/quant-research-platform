'use client';

import { useState } from 'react';
import Link from 'next/link';
import { ChevronDown } from 'lucide-react';

import { COMMUNITY_PORTAL_CLASS } from './community-font';
import { AllPostsView } from './all-posts-view';
import { FeaturedPosts, NewPostCallout, RecentActivity } from './community-home-sections';
import { CommunityBreadcrumb } from './community-breadcrumb';
import { ErrorState } from '@/components/data/error-state';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Skeleton } from '@/components/ui/skeleton';
import { useTopics } from '@/lib/api/queries/community';

type View = 'topics' | 'posts';

const VIEW_LABELS: Record<View, string> = {
  topics: 'Community Topics',
  posts: 'All community posts',
};

export default function CommunityPage() {
  const query = useTopics();
  const [search, setSearch] = useState('');
  const [view, setView] = useState<View>('topics');

  const searchInput = (
    <input
      type="search"
      placeholder="Search"
      value={search}
      onChange={(e) => setSearch(e.target.value)}
      className="w-full max-w-xs rounded-md border border-[#d8dcde] bg-white px-3 py-1.5 text-sm text-[#333333]"
    />
  );

  const viewMenu = (
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger className="flex items-center gap-1.5 text-lg font-normal text-[#333333] focus:outline-none">
        {VIEW_LABELS[view]}
        <ChevronDown className="h-4 w-4" aria-hidden="true" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className={`min-w-[180px] ${COMMUNITY_PORTAL_CLASS}`}>
        <DropdownMenuCheckboxItem
          checked={view === 'topics'}
          onSelect={() => setView('topics')}
        >
          Show topics
        </DropdownMenuCheckboxItem>
        <DropdownMenuCheckboxItem checked={view === 'posts'} onSelect={() => setView('posts')}>
          Show all posts
        </DropdownMenuCheckboxItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );

  const newPostButton = (
    <Button asChild size="sm" className="shrink-0 bg-[#1f73b7] text-white hover:bg-[#144a75]">
      <Link href="/community/posts/new">New post</Link>
    </Button>
  );

  if (view === 'posts') {
    return (
      <div>
        <CommunityBreadcrumb
          segments={[{ label: 'WorldQuant BRAIN', href: '/' }, { label: 'Community' }]}
          right={searchInput}
        />
        <div className="mx-auto max-w-[1160px] px-4 py-10">
          <div className="mb-10 flex items-center justify-between gap-4">
            {viewMenu}
            {newPostButton}
          </div>
          <AllPostsView titleFilter={search} />
        </div>
      </div>
    );
  }

  if (query.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-5xl" />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  if (!query.data) return null;

  const topics = query.data.items.filter((topic) =>
    topic.name.toLowerCase().includes(search.toLowerCase()),
  );

  return (
    <div>
      <CommunityBreadcrumb
        segments={[{ label: 'WorldQuant BRAIN', href: '/' }, { label: 'Community' }]}
        right={searchInput}
      />

      <div className="mx-auto max-w-[1160px] px-4 py-10">
        <div className="mb-10 flex items-center justify-between gap-4">
          {viewMenu}
          {newPostButton}
        </div>
        <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-6">
          {topics.map((topic, index) => {
            const isLastPair = !search && index >= topics.length - 2;
            return (
              <Link
                key={topic.id}
                href={`/community/topics/${topic.id}-${topic.slug}`}
                className={`flex min-h-[150px] flex-col items-center justify-center rounded-md bg-[#efefef] p-8 text-center transition-colors hover:bg-[#e4e4e4] ${isLastPair ? 'lg:col-span-3' : 'lg:col-span-2'}`}
              >
                <div className="text-lg font-semibold text-[#333333]">{topic.name}</div>
                {topic.description && (
                  <div className="mt-2 text-sm text-[#68737d]">{topic.description}</div>
                )}
                <div className="mt-4 text-xs text-[#68737d]">{topic.post_count} posts</div>
              </Link>
            );
          })}
          {topics.length === 0 && (
            <div className="col-span-full py-8 text-center text-sm text-[#68737d]">
              No topics match your search.
            </div>
          )}
        </div>
        {!search && (
          <>
            <FeaturedPosts />
            <RecentActivity />
            <NewPostCallout />
          </>
        )}
      </div>
    </div>
  );
}
