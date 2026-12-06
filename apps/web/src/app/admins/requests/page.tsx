'use client';

import Link from 'next/link';
import React, { useState } from 'react';

import { timeAgo } from '@/app/community/community-format';
import { helpTypeLabel } from '@/app/community/requests/request-constants';
import { StatusBadge } from '@/app/community/requests/status-badge';
import { PageHeader } from '../page-header';
import { ErrorState } from '@/components/data/error-state';
import { Skeleton } from '@/components/ui/skeleton';
import { useAdminRequests, type AdminRequestsParams } from '@/lib/api/queries/admins';

type StatusTab = NonNullable<AdminRequestsParams['status']>;

const TABS: { value: StatusTab; label: string; key?: 'open' | 'awaiting_reply' | 'solved' }[] = [
  { value: 'open', label: 'Open', key: 'open' },
  { value: 'awaiting_reply', label: 'Awaiting reply', key: 'awaiting_reply' },
  { value: 'solved', label: 'Solved', key: 'solved' },
  { value: '', label: 'All' },
];

export default function AdminRequestsPage() {
  const [status, setStatus] = useState<StatusTab>('open');
  const [assignee, setAssignee] = useState<'' | 'me' | 'unassigned'>('');
  const [q, setQ] = useState('');
  const [page, setPage] = useState(1);

  const query = useAdminRequests({ status, assignee, q: q.trim(), page, size: 20 });
  const data = query.data;
  const counts = data?.counts;
  const allCount = counts ? counts.open + counts.awaiting_reply + counts.solved : 0;

  return (
    <div>
      <PageHeader
        title="Requests"
        description="Support requests from community members. Open a request to reply, then mark it solved."
      />

      <div className="mb-4 flex gap-6 border-b border-[#d8dcde]">
        {TABS.map((tab) => (
          <button
            key={tab.label}
            type="button"
            onClick={() => {
              setStatus(tab.value);
              setPage(1);
            }}
            className={`flex items-center gap-1.5 border-b-2 py-2.5 text-sm font-medium ${
              status === tab.value
                ? 'border-[#00b0ff] font-semibold text-[#333333]'
                : 'border-transparent text-[#68737d] hover:text-[#333333]'
            }`}
          >
            {tab.label}
            <span className="inline-block rounded-[10px] bg-[#e9ebed] px-2 py-0.5 text-[11px] font-semibold text-[#333333]">
              {tab.key ? (counts?.[tab.key] ?? 0) : allCount}
            </span>
          </button>
        ))}
      </div>

      <div className="rounded border border-[#d8dcde] bg-white">
        <div className="flex flex-wrap items-center gap-2.5 border-b border-[#e9ebed] p-3 text-[13px]">
          <select
            value={assignee}
            aria-label="Filter by assignee"
            onChange={(e) => {
              setAssignee(e.target.value as '' | 'me' | 'unassigned');
              setPage(1);
            }}
            className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-[13px] focus:border-[#00b0ff] focus:outline-none"
          >
            <option value="">Anyone</option>
            <option value="me">Assigned to me</option>
            <option value="unassigned">Unassigned</option>
          </select>
          <input
            type="search"
            value={q}
            placeholder="Search subject"
            aria-label="Search subject"
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
            }}
            className="w-[240px] rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-[13px] focus:border-[#00b0ff] focus:outline-none"
          />
          <span className="ml-auto text-xs text-[#68737d]">{data?.total ?? 0} requests</span>
        </div>

        {query.isLoading && <Skeleton className="m-4 h-40" />}
        {query.error && <ErrorState error={query.error} onRetry={() => query.refetch()} />}

        {data && (
          <table className="w-full table-fixed border-collapse">
            <colgroup>
              <col />
              <col style={{ width: '150px' }} />
              <col style={{ width: '130px' }} />
              <col style={{ width: '130px' }} />
              <col style={{ width: '120px' }} />
            </colgroup>
            <thead>
              <tr className="border-b border-[#d8dcde] text-left text-xs font-semibold text-[#68737d]">
                <th className="px-4 py-2.5">Subject</th>
                <th className="px-4 py-2.5">Requester</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Assignee</th>
                <th className="px-4 py-2.5">Last activity</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={r.id} className="hover:bg-[#f8f9f9]">
                  <td className="border-b border-[#e9ebed] px-4 py-3 align-top">
                    <Link
                      href={`/admins/requests/${r.id}`}
                      className="text-[15px] font-semibold text-[#1f73b7] hover:underline"
                    >
                      {r.subject}
                    </Link>
                    <div className="mt-0.5 text-xs text-[#68737d]">
                      #{r.id} · {helpTypeLabel(r.help_type)} · {r.category}
                    </div>
                  </td>
                  <td className="break-all border-b border-[#e9ebed] px-4 py-3 text-xs align-top">
                    {r.requester_username}
                  </td>
                  <td className="border-b border-[#e9ebed] px-4 py-3 align-top">
                    <StatusBadge status={r.status} />
                  </td>
                  <td className="break-all border-b border-[#e9ebed] px-4 py-3 text-xs text-[#68737d] align-top">
                    {r.assignee_username ?? '—'}
                  </td>
                  <td className="border-b border-[#e9ebed] px-4 py-3 text-xs text-[#68737d] align-top">
                    {timeAgo(r.last_activity_at)}
                  </td>
                </tr>
              ))}
              {data.items.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-xs text-[#68737d]">
                    No requests here.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}

        {data && data.pages > 1 && (
          <div className="flex items-center justify-between border-t border-[#e9ebed] px-4 py-3 text-xs text-[#68737d]">
            <span>
              Page {data.page} of {data.pages}
            </span>
            <div className="flex gap-1.5">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1 font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-45"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={page >= data.pages}
                onClick={() => setPage((p) => p + 1)}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1 font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-45"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
