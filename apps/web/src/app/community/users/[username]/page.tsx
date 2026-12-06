'use client';

import { useState } from 'react';
import Link from 'next/link';
import { FileText, MessageSquare } from 'lucide-react';

import { ErrorState } from '@/components/data/error-state';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Avatar, countLabel, timeAgo } from '@/app/community/community-format';
import { FilterMenu } from '@/app/community/filter-menu';
import {
  useUserActivity,
  useUserProfile,
  type UserActivityKind,
  type UserActivitySort,
} from '@/lib/api/queries/community';
import { useResolvedParams } from '@/lib/use-resolved-params';

const PAGE_SIZE = 20;

type ProfileTab = 'activity' | 'badges' | 'posts' | 'comments';

function formatMemberSince(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
}

function PaginationFooter({
  page, pages, onPrev, onNext,
}: { page: number; pages: number; onPrev: () => void; onNext: () => void }) {
  if (pages <= 1) return null;
  return (
    <div className="mt-4 flex items-center justify-between text-sm">
      <Button
        variant="outline"
        size="sm"
        className="border-[#d8dcde] bg-white text-[#333333] hover:bg-[#f8f9f9]"
        disabled={page <= 1}
        onClick={onPrev}
      >
        Previous
      </Button>
      <span className="text-[#68737d]">Page {page} of {pages}</span>
      <Button
        variant="outline"
        size="sm"
        className="border-[#d8dcde] bg-white text-[#333333] hover:bg-[#f8f9f9]"
        disabled={page >= pages}
        onClick={onNext}
      >
        Next
      </Button>
    </div>
  );
}

function ActivityPane({
  username, page, onPageChange,
}: { username: string; page: number; onPageChange: (p: number) => void }) {
  const query = useUserActivity(username, { page, size: PAGE_SIZE });
  if (query.isLoading) return <Skeleton className="h-48 w-full" />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  if (!query.data) return null;
  return (
    <>
      {query.data.items.length === 0 ? (
        <p className="py-8 text-sm text-[#68737d]">No activity yet.</p>
      ) : (
        <ul className="ml-[10px] border-l border-[#d8dcde] pl-6">
          {query.data.items.map((item) => {
            const isPost = item.kind === 'post';
            const Icon = isPost ? FileText : MessageSquare;
            return (
              <li key={`${item.kind}-${item.item_id}`} className="relative mb-8">
                <Icon
                  className="absolute -left-[33px] top-3 h-4 w-4 bg-white text-[#a0aab2]"
                  aria-hidden="true"
                />
                <div className="flex items-center gap-3 text-[15px] text-[#333333]">
                  <Avatar username={username} sizeClass="h-10 w-10 text-sm" />
                  <span>
                    <strong className="font-semibold">{username}</strong>{' '}
                    {isPost ? 'created a post' : 'commented'}, {timeAgo(item.created_at)}
                  </span>
                </div>
                <div className="ml-[52px] mt-3 rounded bg-[#f6f6f6] p-5">
                  {isPost && (
                    <Link
                      href={`/community/posts/${item.post_id}`}
                      className="mb-1 block text-lg font-semibold text-[#333333] hover:text-[#1f73b7]"
                    >
                      {item.post_title}
                    </Link>
                  )}
                  <div className="mb-3 flex flex-wrap items-center gap-1 text-sm text-[#555555]">
                    <span>Community</span>
                    <span aria-hidden="true">&rsaquo;</span>
                    <span>{item.topic_name}</span>
                    {!isPost && (
                      <>
                        <span aria-hidden="true">&rsaquo;</span>
                        <Link href={`/community/posts/${item.post_id}`} className="hover:underline">
                          {item.post_title}
                        </Link>
                      </>
                    )}
                  </div>
                  <ActivityBody item={item} className="" />
                  <div className="mt-3 flex flex-wrap items-center gap-2 text-sm text-[#68737d]">
                    {!isPost && (
                      <>
                        <Link
                          href={`/community/posts/${item.post_id}#comment-${item.item_id}`}
                          className="text-[#4db8e8] hover:underline"
                        >
                          View comment
                        </Link>
                        <span aria-hidden="true">&middot;</span>
                      </>
                    )}
                    <span>{username}</span>
                    <span aria-hidden="true">&middot;</span>
                    <span>{timeAgo(item.created_at)}</span>
                    <span aria-hidden="true">&middot;</span>
                    {isPost && (
                      <>
                        <span>{countLabel(item.post_comment_count, 'comment')}</span>
                        <span aria-hidden="true">&middot;</span>
                      </>
                    )}
                    <span>{countLabel(item.vote_count, 'vote')}</span>
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      <PaginationFooter
        page={query.data.page}
        pages={query.data.pages}
        onPrev={() => onPageChange(page - 1)}
        onNext={() => onPageChange(page + 1)}
      />
    </>
  );
}

function ActivityBody({
  item, className,
}: {
  item: { body_excerpt: string; removal?: { label: string } | null };
  className: string;
}) {
  if (item.removal) {
    return (
      <div className={`${className} flex flex-wrap items-center gap-2 text-sm text-[#68737d]`}>
        <span className="inline-block rounded-[10px] bg-[#fbe9eb] px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap text-[#cc3340]">
          Removed
        </span>
        <span>Removed by a moderator: {item.removal.label}</span>
      </div>
    );
  }
  return <p className={`${className} text-[15px] leading-relaxed text-[#333333]`}>{item.body_excerpt}</p>;
}


const POST_SORTS: { value: UserActivitySort; label: string }[] = [
  { value: 'recent', label: 'Recent activity' },
  { value: 'newest', label: 'Newest' },
  { value: 'votes', label: 'Most votes' },
  { value: 'comments', label: 'Most comments' },
];

const COMMENT_SORTS = POST_SORTS.filter((o) => o.value !== 'comments');

function FlatActivityPane({
  username, kind, sort, onSortChange, page, onPageChange,
}: {
  username: string;
  kind: UserActivityKind;
  sort: UserActivitySort;
  onSortChange: (s: UserActivitySort) => void;
  page: number;
  onPageChange: (p: number) => void;
}) {
  const query = useUserActivity(username, { page, size: PAGE_SIZE, kind, sort });
  const isPost = kind === 'post';
  const options = isPost ? POST_SORTS : COMMENT_SORTS;
  const Icon = isPost ? FileText : MessageSquare;

  return (
    <>
      <h2 className="text-2xl font-light text-[#333333]">{isPost ? 'Posts' : 'Comments'}</h2>
      <div className="mt-3 flex items-center justify-between border-b border-[#e9ebed] pb-3 text-sm">
        <span className="text-[#68737d]">Recent activity by {username}</span>
        <FilterMenu
          triggerLabel={`Sort by ${(options.find((o) => o.value === sort)?.label ?? '').toLowerCase()}`}
          value={sort}
          options={options}
          onChange={onSortChange}
        />
      </div>

      {query.isLoading && <Skeleton className="mt-6 h-48 w-full" />}
      {query.error && <ErrorState error={query.error} onRetry={() => query.refetch()} />}
      {query.data && (
        <>
          {query.data.items.length === 0 ? (
            <p className="py-8 text-sm text-[#68737d]">{isPost ? 'No posts yet.' : 'No comments yet.'}</p>
          ) : (
            <ul>
              {query.data.items.map((item) => (
                <li key={`${item.kind}-${item.item_id}`} className="relative border-b border-[#e9ebed] py-6 pl-8">
                  <Icon className="absolute left-0 top-7 h-4 w-4 text-[#a0aab2]" aria-hidden="true" />
                  {isPost && (
                    <Link
                      href={`/community/posts/${item.post_id}`}
                      className="block text-lg font-semibold text-[#333333] hover:text-[#1f73b7]"
                    >
                      {item.post_title}
                    </Link>
                  )}
                  <div className={`${isPost ? 'mt-2' : ''} flex flex-wrap items-center gap-1 text-sm text-[#555555]`}>
                    <span>Community</span>
                    <span aria-hidden="true">&rsaquo;</span>
                    <span>{item.topic_name}</span>
                    {!isPost && (
                      <>
                        <span aria-hidden="true">&rsaquo;</span>
                        <Link href={`/community/posts/${item.post_id}`} className="hover:underline">
                          {item.post_title}
                        </Link>
                      </>
                    )}
                  </div>
                  <ActivityBody item={item} className="mt-3" />
                  <div className="mt-3 flex flex-wrap items-center gap-2 text-sm text-[#68737d]">
                    {!isPost && (
                      <>
                        <Link
                          href={`/community/posts/${item.post_id}#comment-${item.item_id}`}
                          className="text-[#4db8e8] hover:underline"
                        >
                          View comment
                        </Link>
                        <span aria-hidden="true">&middot;</span>
                      </>
                    )}
                    <span>{username}</span>
                    <span aria-hidden="true">&middot;</span>
                    <span>{timeAgo(item.created_at)}</span>
                    <span aria-hidden="true">&middot;</span>
                    {isPost && (
                      <>
                        <span>{countLabel(item.post_comment_count, 'comment')}</span>
                        <span aria-hidden="true">&middot;</span>
                      </>
                    )}
                    <span>{countLabel(item.vote_count, 'vote')}</span>
                  </div>
                </li>
              ))}
            </ul>
          )}
          <PaginationFooter
            page={query.data.page}
            pages={query.data.pages}
            onPrev={() => onPageChange(page - 1)}
            onNext={() => onPageChange(page + 1)}
          />
        </>
      )}
    </>
  );
}

export default function UserProfilePage({ params }: { params: Promise<{ username: string }> }) {
  const resolved = useResolvedParams(params);
  const username = resolved?.username ?? '';
  const [tab, setTab] = useState<ProfileTab>('activity');
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState<UserActivitySort>('recent');

  const profileQuery = useUserProfile(username);

  const changeTab = (next: ProfileTab) => {
    setTab(next);
    setSort('recent');
    setPage(1);
  };

  const changeSort = (next: UserActivitySort) => {
    setSort(next);
    setPage(1);
  };

  if (!resolved || profileQuery.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-4xl" />;
  if (profileQuery.error) {
    return (
      <div className="mx-auto max-w-4xl px-4 py-8">
        <Link href="/community" className="mb-6 inline-block text-sm text-[#333333] hover:underline">
          &larr; Community
        </Link>
        <ErrorState error={profileQuery.error} onRetry={() => profileQuery.refetch()} />
      </div>
    );
  }
  if (!profileQuery.data) return null;

  const profile = profileQuery.data;

  const tabs: [ProfileTab, string][] = [
    ['activity', 'Activity overview'],
    ['badges', 'Badges (0)'],
    ['posts', `Posts (${profile.post_count})`],
    ['comments', `Comments (${profile.comment_count})`],
  ];

  return (
    <div>
      <section className="bg-[#f6f6f6]">
        <div className="mx-auto max-w-[1160px] px-4 pb-8 pt-4">
          <Link href="/community" className="mb-4 inline-block text-sm text-[#333333] hover:underline">
            &larr; Community
          </Link>

          <div className="flex flex-wrap items-start justify-between gap-8">
            <div>
              <div className="flex items-center gap-4">
                <Avatar username={profile.username} sizeClass="h-[65px] w-[65px] text-2xl" />
                <h1 className="text-[32px] font-semibold leading-tight text-[#333333]">{profile.username}</h1>
              </div>
              <dl className="mt-6 flex flex-wrap gap-x-10 gap-y-4 text-sm">
                <div>
                  <dt className="text-[#68737d]">Total activity</dt>
                  <dd className="mt-1 text-[#333333]">{profile.post_count + profile.comment_count}</dd>
                </div>
                <div>
                  <dt className="text-[#68737d]">Last activity</dt>
                  <dd className="mt-1 text-[#333333]">
                    {profile.last_activity_at ? timeAgo(profile.last_activity_at) : 'No activity yet'}
                  </dd>
                </div>
                <div>
                  <dt className="text-[#68737d]">Member since</dt>
                  <dd className="mt-1 text-[#333333]">{formatMemberSince(profile.member_since)}</dd>
                </div>
              </dl>
            </div>

            <dl className="grid grid-cols-[auto_auto] gap-x-8 gap-y-3 text-sm">
              <dt className="text-[#68737d]">Votes</dt>
              <dd className="text-[#333333]">{profile.vote_count}</dd>
            </dl>
          </div>
        </div>
      </section>

      <nav className="bg-[#efefef]" aria-label="Profile sections">
        <div className="mx-auto flex max-w-[1160px] flex-wrap gap-8 px-4 text-sm">
          {tabs.map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => changeTab(key)}
              className={`border-b-[3px] py-4 text-[#555555] ${
                tab === key ? 'border-[#00b0ff]' : 'border-transparent hover:text-[#333333]'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </nav>

      <div className="mx-auto max-w-[1160px] px-4 py-10">
        <div className="min-w-0 max-w-[830px]">
          {tab === 'activity' && (
            <>
              <h2 className="text-2xl font-light text-[#333333]">Activity overview</h2>
              <p className="mb-8 mt-3 text-sm text-[#68737d]">Latest activity by {profile.username}</p>
              <ActivityPane username={username} page={page} onPageChange={setPage} />
            </>
          )}
          {tab === 'badges' && <p className="py-8 text-sm text-[#68737d]">No badges yet.</p>}
          {(tab === 'posts' || tab === 'comments') && (
            <FlatActivityPane
              key={tab}
              username={username}
              kind={tab === 'posts' ? 'post' : 'comment'}
              sort={sort}
              onSortChange={changeSort}
              page={page}
              onPageChange={setPage}
            />
          )}
        </div>
      </div>
    </div>
  );
}
