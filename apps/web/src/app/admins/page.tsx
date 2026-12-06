'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { useAdminMe, useAdminOverview } from '@/lib/api/queries/admins';
import { timeAgo } from '@/app/community/community-format';
import { Skeleton } from '@/components/ui/skeleton';
import { ErrorState } from '@/components/data/error-state';
import { LatestFeed } from './moderation/latest-feed';
import { OverviewDashboard } from './overview-dashboard';
import { PageHeader } from './page-header';
import { RemoveDialog, type RemoveTarget } from './moderation/remove-dialog';
import type { components } from '@/lib/api/schema';

type QueueItem = components['schemas']['QueueItemResponse'];
type AuditEntry = components['schemas']['AuditEntryResponse'];

function formatAuditAction(audit: AuditEntry): string {
  switch (audit.action) {
    case 'post.remove':
      return `removed a post for ${audit.reason || 'unspecified reason'}`;
    case 'comment.remove':
      return `removed a comment for ${audit.reason || 'unspecified reason'}`;
    case 'post.restore':
      return 'restored a post';
    case 'comment.restore':
      return 'restored a comment';
    case 'request.reply':
      return 'replied to a support request';
    case 'request.solve':
      return 'marked a support request solved';
    case 'request.status':
      return 'changed a support request status';
    case 'staff.grant':
      return 'granted moderator role';
    case 'staff.revoke':
      return 'revoked moderator role';
    case 'topic.create':
      return 'created a topic';
    case 'topic.update':
      return 'updated a topic';
    case 'topic.delete':
      return 'deleted a topic';
    case 'faq_article.create':
      return 'created an FAQ article';
    case 'faq_article.update':
      return 'updated an FAQ article';
    case 'faq_article.delete':
      return 'deleted an FAQ article';
    case 'faq_category.create':
      return 'created an FAQ category';
    case 'faq_category.update':
      return 'updated an FAQ category';
    case 'faq_category.delete':
      return 'deleted an FAQ category';
    default:
      return `${audit.action} on ${audit.target_type}`;
  }
}

export default function AdminOverviewPage() {
  const [removeTarget, setRemoveTarget] = useState<RemoveTarget | null>(null);

  const meQuery = useAdminMe();
  const overviewQuery = useAdminOverview();

  const isLead = meQuery.data?.role === 'lead';

  if (overviewQuery.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (overviewQuery.error) {
    return (
      <ErrorState error={overviewQuery.error} onRetry={() => overviewQuery.refetch()} />
    );
  }

  const overview = overviewQuery.data;
  if (!overview) return null;

  const latestPosts = overview.latest_posts.slice(0, 5);
  const latestComments = overview.latest_comments.slice(0, 5);
  const latestAudit = overview.latest_audit.slice(0, 5);

  return (
    <div>
      <PageHeader title="Overview" description="What happened in the community recently." />

      <OverviewDashboard />

      <div className="mb-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="min-w-0 rounded border border-[#d8dcde] bg-white">
          <h2 className="flex items-center justify-between border-b border-[#e9ebed] px-4 py-3.5 text-sm font-semibold text-[#333333]">
            Latest posts{' '}
            <Link
              href="/admins/moderation"
              className="text-xs font-medium text-[#1f73b7] hover:underline"
            >
              Open moderation
            </Link>
          </h2>
          <LatestFeed
            items={latestPosts}
            emptyText="No posts yet."
            onRemove={(item) => setRemoveTarget({ kind: item.kind, id: item.id })}
          />
        </div>

        <div className="min-w-0 rounded border border-[#d8dcde] bg-white">
          <h2 className="flex items-center justify-between border-b border-[#e9ebed] px-4 py-3.5 text-sm font-semibold text-[#333333]">
            Latest comments{' '}
            <Link
              href="/admins/moderation"
              className="text-xs font-medium text-[#1f73b7] hover:underline"
            >
              Open moderation
            </Link>
          </h2>
          <LatestFeed
            items={latestComments}
            emptyText="No comments yet."
            onRemove={(item) => setRemoveTarget({ kind: item.kind, id: item.id })}
          />
        </div>
      </div>

      {isLead && (
        <div className="rounded border border-[#d8dcde] bg-white">
          <h2 className="flex items-center justify-between border-b border-[#e9ebed] px-4 py-3.5 text-sm font-semibold text-[#333333]">
            Recent team activity{' '}
            <Link href="/admins/audit" className="text-xs font-medium text-[#1f73b7] hover:underline">
              Open audit log
            </Link>
          </h2>
          <ul>
            {latestAudit.map((audit: AuditEntry) => (
              <li
                key={audit.id}
                className="flex items-baseline gap-3 border-b border-[#e9ebed] px-4 py-3 text-[13px] text-[#333333] last:border-b-0"
              >
                <span className="w-[110px] shrink-0 text-xs text-[#68737d]">{timeAgo(audit.created_at)}</span>
                <span>
                  <b className="font-semibold">
                    {audit.actor_username || (audit.actor_kind === 'cli' ? 'cli' : 'staff')}
                  </b>{' '}
                  {formatAuditAction(audit)}
                </span>
              </li>
            ))}
            {latestAudit.length === 0 && (
              <li className="px-4 py-8 text-center text-xs text-[#68737d]">No recent activity.</li>
            )}
          </ul>
        </div>
      )}

      <RemoveDialog
        target={removeTarget}
        open={removeTarget !== null}
        onOpenChange={(open) => {
          if (!open) setRemoveTarget(null);
        }}
      />
    </div>
  );
}
