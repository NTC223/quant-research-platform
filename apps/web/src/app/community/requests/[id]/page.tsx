'use client';

import React from 'react';

import { CommunityBreadcrumb } from '@/app/community/community-breadcrumb';
import { Avatar, timeAgo } from '@/app/community/community-format';
import { ErrorState } from '@/components/data/error-state';
import { Skeleton } from '@/components/ui/skeleton';
import { useRequest } from '@/lib/api/queries/requests';
import { useResolvedParams } from '@/lib/use-resolved-params';
import { AttachmentList } from '../attachment-list';
import { helpTypeLabel } from '../request-constants';
import { RequestComposer } from '../request-composer';
import { RequestsSubnav } from '../requests-subnav';
import { StatusBadge } from '../status-badge';

export default function RequestDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const resolved = useResolvedParams(params);
  const idStr = resolved?.id ?? '';
  const numericId = Number(idStr);

  const query = useRequest(numericId);

  const breadcrumbSegments = [
    { label: 'WorldQuant BRAIN', href: '/' },
    { label: 'My activities', href: '/community/requests' },
  ];

  if (query.isLoading || !resolved) {
    return (
      <div>
        <RequestsSubnav />
        <CommunityBreadcrumb segments={breadcrumbSegments} />
        <main className="mx-auto max-w-[1160px] px-4 py-8">
          <Skeleton className="h-64 w-full" />
        </main>
      </div>
    );
  }

  if (query.error || !query.data || Number.isNaN(numericId) || numericId <= 0) {
    return (
      <div>
        <RequestsSubnav />
        <CommunityBreadcrumb segments={breadcrumbSegments} />
        <main className="mx-auto max-w-[1160px] px-4 py-8">
          <ErrorState
            error={query.error ?? new Error('Request not found')}
            onRetry={() => query.refetch()}
          />
        </main>
      </div>
    );
  }

  const request = query.data;
  const requestAttachments = request.attachments ?? [];
  const comments = request.comments ?? [];
  const allAttachments = [
    ...requestAttachments,
    ...comments.flatMap((c) => c.attachments ?? []),
  ];

  return (
    <div>
      <RequestsSubnav />
      <CommunityBreadcrumb segments={breadcrumbSegments} />

      <main className="mx-auto max-w-[1160px] px-4 py-8">
        <h1 className="mb-6 text-3xl font-bold text-[#333333]">{request.subject}</h1>

        <div className="flex flex-col gap-8 lg:flex-row">
          <div className="min-w-0 flex-1">
            <article data-testid="request-body" className="border-b border-[#e9ebed] pb-8">
              <div className="flex items-start gap-3">
                <Avatar username={request.requester_username} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-[#4db8e8]">
                      {request.requester_name}
                    </span>
                    <span className="text-xs text-[#68737d]">
                      {timeAgo(request.created_at)}
                    </span>
                  </div>
                  <div className="mt-4 whitespace-pre-wrap text-sm text-[#333333]">
                    {request.description}
                  </div>
                  {requestAttachments.length > 0 && (
                    <AttachmentList attachments={requestAttachments} className="mt-4" />
                  )}
                </div>
              </div>
            </article>

            {comments.length > 0 && (
              <div className="space-y-6 pt-6">
                {comments.map((comment) => (
                  <article
                    key={comment.id}
                    data-testid={`request-comment-${comment.id}`}
                    className="border-b border-[#e9ebed] pb-6"
                  >
                    <div className="flex items-start gap-3">
                      <div className="relative">
                        <Avatar username={comment.author_username} />
                        {comment.is_staff && (
                          <span
                            aria-label="Support staff"
                            className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-[#00b0ff]"
                          />
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-[#333333]">
                            {comment.author_name}
                          </span>
                          <span className="text-xs text-[#68737d]">
                            {timeAgo(comment.created_at)}
                          </span>
                        </div>
                        <div className="mt-3 whitespace-pre-wrap text-sm text-[#333333]">
                          {comment.body}
                        </div>
                        {comment.attachments && comment.attachments.length > 0 && (
                          <AttachmentList
                            attachments={comment.attachments}
                            className="mt-4"
                          />
                        )}
                      </div>
                    </div>
                  </article>
                ))}
              </div>
            )}

            <RequestComposer request={request} />
          </div>

          <aside className="w-full shrink-0 self-start rounded-sm bg-[#f6f6f6] p-6 lg:w-80">
            <dl className="text-sm">
              <dt className="text-xs font-semibold text-[#68737d]">Requester</dt>
              <dd className="mb-4 mt-1 text-[#333333]">{request.requester_name}</dd>

              <dt className="text-xs font-semibold text-[#68737d]">Created</dt>
              <dd className="mb-4 mt-1 text-[#333333]">{timeAgo(request.created_at)}</dd>

              <dt className="text-xs font-semibold text-[#68737d]">Last activity</dt>
              <dd className="mb-4 mt-1 text-[#333333]">
                {timeAgo(request.last_activity_at)}
              </dd>

              <dt className="text-xs font-semibold text-[#68737d]">Assigned to</dt>
              <dd className="mb-4 mt-1 text-[#333333]">
                {request.assignee_username ?? '—'}
              </dd>

              <dt className="text-xs font-semibold text-[#68737d]">Id</dt>
              <dd className="mb-4 mt-1 text-[#333333]">#{request.id}</dd>

              <dt className="text-xs font-semibold text-[#68737d]">Status</dt>
              <dd className="mb-4 mt-1">
                <StatusBadge status={request.status} />
              </dd>

              <dt className="text-xs font-semibold text-[#68737d]">Priority</dt>
              <dd className="mb-4 mt-1 text-[#333333]">{request.priority ?? '—'}</dd>

              <dt className="text-xs font-semibold text-[#68737d]">
                What do you need help with?
              </dt>
              <dd className="mb-4 mt-1 text-[#333333]">
                {helpTypeLabel(request.help_type)}
              </dd>

              <dt className="text-xs font-semibold text-[#68737d]">Category</dt>
              <dd className="mb-4 mt-1 text-[#333333]">{request.category}</dd>

              <dt className="text-xs font-semibold text-[#68737d]">Attachments</dt>
              <dd className="mt-1 text-[#333333]">
                {allAttachments.length > 0 ? (
                  <AttachmentList attachments={allAttachments} />
                ) : (
                  '—'
                )}
              </dd>
            </dl>
          </aside>
        </div>
      </main>
    </div>
  );
}
