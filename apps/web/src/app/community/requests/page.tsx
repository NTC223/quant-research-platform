'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { Search } from 'lucide-react';

import { ErrorState } from '@/components/data/error-state';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { timeAgo } from '@/app/community/community-format';
import {
  type RequestStatus,
  STATUS_FILTER_OPTIONS,
} from '@/app/community/requests/request-constants';
import { RequestsSubnav } from '@/app/community/requests/requests-subnav';
import { StatusBadge } from '@/app/community/requests/status-badge';
import { useMyRequests } from '@/lib/api/queries/requests';

const PAGE_SIZE = 20;

function PaginationFooter({
  page,
  pages,
  onPrev,
  onNext,
}: {
  page: number;
  pages: number;
  onPrev: () => void;
  onNext: () => void;
}) {
  if (pages <= 1) return null;
  return (
    <div className="mt-6 flex items-center justify-between text-sm">
      <Button
        variant="outline"
        size="sm"
        className="border-[#d8dcde] bg-white text-[#333333] hover:bg-[#f8f9f9]"
        disabled={page <= 1}
        onClick={onPrev}
      >
        Previous
      </Button>
      <span className="text-[#68737d]">
        Page {page} of {pages}
      </span>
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

export default function RequestsPage() {
  const [searchInput, setSearchInput] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [status, setStatus] = useState<RequestStatus | ''>('');
  const [page, setPage] = useState(1);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedQ(searchInput);
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const handleStatusChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    setStatus(e.target.value as RequestStatus | '');
    setPage(1);
  };

  const query = useMyRequests({
    status: status || undefined,
    q: debouncedQ.trim() || undefined,
    page,
    size: PAGE_SIZE,
  });

  const hasFilter = Boolean(status || debouncedQ.trim());
  const items = query.data?.items ?? [];

  return (
    <div>
      <RequestsSubnav />

      <main className="mx-auto max-w-[1160px] px-4 py-8">
        <h1 className="text-3xl font-bold text-[#333333]">My requests</h1>

        <div className="mt-6 border-b border-[#d8dcde]">
          <span className="inline-block border-b-2 border-[#00b0ff] pb-3 text-sm font-semibold text-[#333333]">
            My requests
          </span>
        </div>

        <div className="mt-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative">
            <Search
              className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#68737d]"
              aria-hidden="true"
            />
            <input
              type="text"
              placeholder="Search requests"
              aria-label="Search requests"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              className="h-9 w-full rounded border border-[#d8dcde] bg-white pl-9 pr-3 text-sm text-[#333333] placeholder:text-[#68737d] focus:border-[#00b0ff] focus:outline-none sm:w-64"
            />
          </div>

          <div className="flex items-center gap-2 text-sm text-[#68737d]">
            <label htmlFor="status-filter">Status:</label>
            <select
              id="status-filter"
              value={status}
              onChange={handleStatusChange}
              className="h-9 rounded border border-[#d8dcde] bg-white px-3 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            >
              {STATUS_FILTER_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="mt-6 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-[#d8dcde] text-xs font-semibold text-[#68737d]">
                <th scope="col" className="py-3 pr-4 font-semibold">
                  Subject
                </th>
                <th scope="col" className="px-4 py-3 font-semibold">
                  Id
                </th>
                <th scope="col" className="px-4 py-3 font-semibold">
                  Created
                </th>
                <th scope="col" className="px-4 py-3 font-semibold">
                  Last activity ▼
                </th>
                <th scope="col" className="py-3 pl-4 font-semibold">
                  Status
                </th>
              </tr>
            </thead>
            <tbody>
              {query.isLoading ? (
                <tr>
                  <td colSpan={5} className="py-8">
                    <Skeleton className="h-32 w-full" />
                  </td>
                </tr>
              ) : query.error ? (
                <tr>
                  <td colSpan={5} className="py-8">
                    <ErrorState error={query.error} onRetry={() => query.refetch()} />
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-12 text-center text-sm text-[#68737d]">
                    {hasFilter ? 'No requests match your search.' : 'You have no requests yet.'}
                  </td>
                </tr>
              ) : (
                items.map((item) => (
                  <tr
                    key={item.id}
                    className="border-b border-[#e9ebed] transition-colors hover:bg-[#f8f9f9]"
                  >
                    <td className="py-3.5 pr-4">
                      <Link
                        href={`/community/requests/${item.id}`}
                        className="block max-w-[400px] truncate text-[#1f73b7] hover:underline"
                        title={item.subject}
                      >
                        {item.subject}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-[#68737d]">
                      #{item.id}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-[#68737d]">
                      {timeAgo(item.created_at)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-[#68737d]">
                      {timeAgo(item.last_activity_at)}
                    </td>
                    <td className="whitespace-nowrap py-3.5 pl-4">
                      <StatusBadge status={item.status} />
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {query.data && (
          <PaginationFooter
            page={query.data.page}
            pages={query.data.pages}
            onPrev={() => setPage((p) => Math.max(1, p - 1))}
            onNext={() => setPage((p) => p + 1)}
          />
        )}
      </main>
    </div>
  );
}
