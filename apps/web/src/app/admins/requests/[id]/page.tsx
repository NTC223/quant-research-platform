'use client';

import Link from 'next/link';
import React from 'react';

import { Avatar, timeAgo } from '@/app/community/community-format';
import { AttachmentList } from '@/app/community/requests/attachment-list';
import { helpTypeLabel } from '@/app/community/requests/request-constants';
import { RequestComposer } from '@/app/community/requests/request-composer';
import { StatusBadge } from '@/app/community/requests/status-badge';
import { PageHeader } from '@/app/admins/page-header';
import { ErrorState } from '@/components/data/error-state';
import { Skeleton } from '@/components/ui/skeleton';
import { useSetRequestStatus } from '@/lib/api/queries/admins';
import { useRequest } from '@/lib/api/queries/requests';
import { useResolvedParams } from '@/lib/use-resolved-params';

export default function AdminRequestDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const resolved = useResolvedParams(params);
  const id = Number(resolved?.id ?? '');
  const query = useRequest(id);
  const setStatus = useSetRequestStatus(id);

  if (!resolved || query.isLoading) return <Skeleton className="h-64 w-full" />;
  if (query.error || !query.data) {
    return <ErrorState error={query.error ?? new Error('Request not found')} onRetry={() => query.refetch()} />;
  }

  const request = query.data;
  const comments = request.comments ?? [];
  const solved = request.status === 'solved';

  return (
    <div>
      <PageHeader
        title={<>{request.subject} <span className="text-[#68737d]">#{request.id}</span></>}
        description={`From ${request.requester_username}, ${timeAgo(request.created_at)}.`}
        actions={
          <>
            <Link
              href="/admins/requests"
              className="rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
            >
              ← All requests
            </Link>
            <button
              type="button"
              disabled={setStatus.isPending}
              onClick={() => setStatus.mutate(solved ? 'open' : 'solved')}
              className={`rounded border px-3.5 py-1.5 text-[13px] font-medium disabled:opacity-50 ${
                solved
                  ? 'border-[#d8dcde] bg-white text-[#333333] hover:bg-[#f8f9f9]'
                  : 'border-[#00b0ff] bg-[#00b0ff] text-white hover:bg-[#0099e0]'
              }`}
            >
              {solved ? 'Reopen' : 'Mark as solved'}
            </button>
          </>
        }
      />
      {setStatus.error && (
        <p className="mb-3 text-xs text-[#cc3340]">Could not change status. Try again.</p>
      )}

      <div className="flex flex-col gap-6 lg:flex-row">
        <div className="min-w-0 flex-1 rounded border border-[#d8dcde] bg-white p-5">
          <article className="border-b border-[#e9ebed] pb-5">
            <div className="flex items-start gap-3">
              <Avatar username={request.requester_username} />
              <div className="min-w-0 flex-1">
                <span className="font-semibold text-[#1f73b7]">{request.requester_name}</span>{' '}
                <span className="text-xs text-[#68737d]">{timeAgo(request.created_at)}</span>
                <div className="mt-3 whitespace-pre-wrap text-sm">{request.description}</div>
                {(request.attachments ?? []).length > 0 && (
                  <AttachmentList attachments={request.attachments ?? []} className="mt-3" />
                )}
              </div>
            </div>
          </article>

          {comments.map((c) => (
            <article key={c.id} className="border-b border-[#e9ebed] py-5">
              <div className="flex items-start gap-3">
                <Avatar username={c.author_username} />
                <div className="min-w-0 flex-1">
                  <span className="font-semibold">{c.author_name}</span>{' '}
                  {c.is_staff && (
                    <span className="rounded-[10px] bg-[#e3f4fd] px-2 py-0.5 text-[11px] font-semibold text-[#144a75]">
                      Staff
                    </span>
                  )}{' '}
                  <span className="text-xs text-[#68737d]">{timeAgo(c.created_at)}</span>
                  <div className="mt-2 whitespace-pre-wrap text-sm">{c.body}</div>
                  {(c.attachments ?? []).length > 0 && (
                    <AttachmentList attachments={c.attachments ?? []} className="mt-3" />
                  )}
                </div>
              </div>
            </article>
          ))}

          <RequestComposer request={request} />
          <p className="mt-3 text-xs text-[#68737d]">
            Replying emails the requester and sets the status you pick under &ldquo;Submit as&rdquo;.
          </p>
        </div>

        <aside className="w-full shrink-0 self-start rounded border border-[#d8dcde] bg-white p-5 text-sm lg:w-72">
          <dl className="space-y-3">
            <div>
              <dt className="text-xs font-semibold text-[#68737d]">Status</dt>
              <dd className="mt-1"><StatusBadge status={request.status} /></dd>
            </div>
            <div>
              <dt className="text-xs font-semibold text-[#68737d]">Requester</dt>
              <dd className="mt-1 break-all">{request.requester_username}</dd>
            </div>
            <div>
              <dt className="text-xs font-semibold text-[#68737d]">Assigned to</dt>
              <dd className="mt-1">{request.assignee_username ?? '—'}</dd>
            </div>
            <div>
              <dt className="text-xs font-semibold text-[#68737d]">Type</dt>
              <dd className="mt-1">{helpTypeLabel(request.help_type)}</dd>
            </div>
            <div>
              <dt className="text-xs font-semibold text-[#68737d]">Category</dt>
              <dd className="mt-1">{request.category}</dd>
            </div>
            <div>
              <dt className="text-xs font-semibold text-[#68737d]">Created</dt>
              <dd className="mt-1">{timeAgo(request.created_at)}</dd>
            </div>
          </dl>
        </aside>
      </div>
    </div>
  );
}
