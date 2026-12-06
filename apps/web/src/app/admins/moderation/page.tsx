'use client';

import { COMMUNITY_PORTAL_CLASS } from '@/app/community/community-font';
import { formatVnDate, formatVnDateTime, vnDayEnd, vnDayStart } from '@/lib/vn-time';
import React, { useState } from 'react';
import Link from 'next/link';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  useAdminMe,
  useAdminTopics,
  useModerationQueue,
  useRemovedContent,
  useRestoreContent,
  type ModerationQueueParams,
  type RemovalReason,
  type RemovedContentParams,
} from '@/lib/api/queries/admins';
import { REMOVAL_REASON_LABELS } from '@/app/community/removal-notice';
import { timeAgo } from '@/app/community/community-format';
import { ExpandableContent } from '../expandable-content';
import { PageHeader } from '../page-header';
import { LatestFeed } from './latest-feed';
import { RemoveDialog, type RemoveTarget } from './remove-dialog';
import type { components } from '@/lib/api/schema';

type QueueItem = components['schemas']['QueueItemResponse'];
type RemovedItem = components['schemas']['RemovedItemResponse'];

export default function AdminModerationPage() {
  const [activeTab, setActiveTab] = useState<'queue' | 'removed'>('queue');

  const [queueKind, setQueueKind] = useState<'all' | 'post' | 'comment'>('all');
  const [topicId, setTopicId] = useState<number | undefined>(undefined);
  const [since, setSince] = useState<string>('');
  const [until, setUntil] = useState<string>('');
  const [queuePage, setQueuePage] = useState(1);

  const [removedKind, setRemovedKind] = useState<'all' | 'post' | 'comment'>('all');
  const [removedReason, setRemovedReason] = useState<RemovalReason | ''>('');
  const [removedPage, setRemovedPage] = useState(1);

  const [removeTarget, setRemoveTarget] = useState<RemoveTarget | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkTargets, setBulkTargets] = useState<RemoveTarget[]>([]);
  const [restoringTarget, setRestoringTarget] = useState<RemovedItem | null>(null);

  const meQuery = useAdminMe();
  const isLead = meQuery.data?.role === 'lead';

  const topicsQuery = useAdminTopics();

  const queueParams: ModerationQueueParams = {
    kind: queueKind,
    topic_id: topicId,
    since: vnDayStart(since),
    until: vnDayEnd(until),
    page: queuePage,
    size: 20,
  };
  const queueQuery = useModerationQueue(queueParams);

  const removedParams: RemovedContentParams = {
    kind: removedKind,
    reason: removedReason || undefined,
    page: removedPage,
    size: 20,
  };
  const removedQuery = useRemovedContent(removedParams);

  const restoreMutation = useRestoreContent();

  const handleRestoreConfirm = () => {
    if (!restoringTarget) return;
    restoreMutation.mutate(
      { kind: restoringTarget.kind, id: restoringTarget.id },
      {
        onSuccess: () => {
          setRestoringTarget(null);
        },
      },
    );
  };

  const queueTotal = queueQuery.data?.total ?? 0;
  const queueItems = queueQuery.data?.items ?? [];
  const queuePages = queueQuery.data?.pages ?? 1;

  const removedTotal = removedQuery.data?.total ?? 0;
  const removedItems = removedQuery.data?.items ?? [];
  const removedPages = removedQuery.data?.pages ?? 1;

  return (
    <div>
      <PageHeader
        title="Moderation"
        description="Newest posts and comments across all topics. Remove anything that breaks the community guidelines."
        actions={
          <Link
            href="/community/posts/new"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
          >
            New post <span className="text-[#68737d]">(opens community)</span>
          </Link>
        }
      />

      <div className="mb-4 flex gap-6 border-b border-[#d8dcde]">
        <button
          type="button"
          onClick={() => setActiveTab('queue')}
          className={`py-2.5 text-sm font-medium transition-colors ${
            activeTab === 'queue'
              ? 'border-b-2 border-[#00b0ff] font-semibold text-[#333333]'
              : 'border-b-2 border-transparent text-[#68737d] hover:text-[#333333]'
          }`}
        >
          Latest
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('removed')}
          className={`flex items-center gap-1.5 py-2.5 text-sm font-medium transition-colors ${
            activeTab === 'removed'
              ? 'border-b-2 border-[#00b0ff] font-semibold text-[#333333]'
              : 'border-b-2 border-transparent text-[#68737d] hover:text-[#333333]'
          }`}
        >
          Removed{' '}
          <span className="inline-block rounded-[10px] bg-[#e9ebed] px-2 py-0.5 text-[11px] font-semibold text-[#333333]">
            {removedTotal}
          </span>
        </button>
      </div>

      {activeTab === 'queue' && (
        <div className="rounded border border-[#d8dcde] bg-white">
          <div className="flex flex-wrap items-center gap-2.5 border-b border-[#e9ebed] p-3 text-[13px]">
            <select
              value={queueKind}
              aria-label="Filter by type"
              onChange={(e) => {
                setQueueKind(e.target.value as 'all' | 'post' | 'comment');
                setQueuePage(1);
              }}
              className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-[13px] text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            >
              <option value="all">All types</option>
              <option value="post">Posts</option>
              <option value="comment">Comments</option>
            </select>

            <select
              value={topicId ?? ''}
              aria-label="Filter by topic"
              onChange={(e) => {
                const val = e.target.value;
                setTopicId(val ? Number(val) : undefined);
                setQueuePage(1);
              }}
              className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-[13px] text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            >
              <option value="">All topics</option>
              {topicsQuery.data?.items.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>

            <span className="ml-5 text-xs text-[#68737d]">From</span>
            <input
              type="date"
              aria-label="From date"
              value={since}
              onChange={(e) => {
                setSince(e.target.value);
                setQueuePage(1);
              }}
              className="rounded border border-[#d8dcde] bg-white px-2 py-1 text-[13px] text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            />
            <span className="text-xs text-[#68737d]">to</span>
            <input
              type="date"
              aria-label="To date"
              value={until}
              onChange={(e) => {
                setUntil(e.target.value);
                setQueuePage(1);
              }}
              className="rounded border border-[#d8dcde] bg-white px-2 py-1 text-[13px] text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            />

            <span className="ml-auto text-xs text-[#68737d]">{queueTotal} items</span>
          </div>

          {selected.size > 0 && (
            <div className="sticky top-[46px] z-10 flex items-center justify-between border-b border-[#e9b6bb] bg-[#fbe9eb] px-4 py-2 text-[13px]">
              <span className="font-medium text-[#333333]">{selected.size} selected</span>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setSelected(new Set())}
                  className="rounded border border-[#d8dcde] bg-white px-3 py-1 text-xs font-medium hover:bg-[#f8f9f9]"
                >
                  Clear
                </button>
                <button
                  type="button"
                  onClick={() =>
                    setBulkTargets(
                      queueItems
                        .filter((i: QueueItem) => selected.has(`${i.kind}-${i.id}`))
                        .map((i: QueueItem) => ({ kind: i.kind, id: i.id })),
                    )
                  }
                  className="rounded border border-[#cc3340] bg-[#cc3340] px-3 py-1 text-xs font-medium text-white hover:bg-[#b32b36]"
                >
                  Remove selected…
                </button>
              </div>
            </div>
          )}

          <LatestFeed
            items={queueItems}
            selected={selected}
            onToggle={(key) =>
              setSelected((prev) => {
                const next = new Set(prev);
                if (next.has(key)) next.delete(key);
                else next.add(key);
                return next;
              })
            }
            onToggleAll={(checked) =>
              setSelected(
                checked ? new Set(queueItems.map((i: QueueItem) => `${i.kind}-${i.id}`)) : new Set(),
              )
            }
            onRemove={(item) => setRemoveTarget({ kind: item.kind, id: item.id })}
          />

          <div className="flex items-center justify-between border-t border-[#e9ebed] px-4 py-3 text-xs text-[#68737d]">
            <span>
              Showing {queueItems.length > 0 ? (queuePage - 1) * 20 + 1 : 0}–
              {Math.min(queuePage * 20, queueTotal)} of {queueTotal}
            </span>
            <div className="flex gap-1.5">
              <button
                type="button"
                disabled={queuePage <= 1}
                onClick={() => setQueuePage((p) => p - 1)}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:cursor-not-allowed disabled:opacity-45"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={queuePage >= queuePages}
                onClick={() => setQueuePage((p) => p + 1)}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:cursor-not-allowed disabled:opacity-45"
              >
                Next
              </button>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'removed' && (
        <div className="rounded border border-[#d8dcde] bg-white">
          <div className="flex flex-wrap items-center gap-2.5 border-b border-[#e9ebed] p-3 text-[13px]">
            <select
              value={removedKind}
              aria-label="Filter removed by type"
              onChange={(e) => {
                setRemovedKind(e.target.value as 'all' | 'post' | 'comment');
                setRemovedPage(1);
              }}
              className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-[13px] text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            >
              <option value="all">All types</option>
              <option value="post">Posts</option>
              <option value="comment">Comments</option>
            </select>

            <select
              value={removedReason}
              aria-label="Filter removed by reason"
              onChange={(e) => {
                setRemovedReason(e.target.value as RemovalReason | '');
                setRemovedPage(1);
              }}
              className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-[13px] text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            >
              <option value="">All reasons</option>
              {Object.entries(REMOVAL_REASON_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <span className="ml-auto text-xs text-[#68737d]">{removedTotal} items</span>

            {!isLead && (
              <span className="ml-auto text-xs text-[#68737d]">
                Only team leads can restore content.
              </span>
            )}
          </div>

          <table className="w-full table-fixed border-collapse">
            <colgroup>
              <col style={{ width: '124px' }} />
              <col />
              <col style={{ width: '220px' }} />
              <col style={{ width: '130px' }} />
              <col style={{ width: '100px' }} />
              <col style={{ width: isLead ? '200px' : '130px' }} />
            </colgroup>
            <thead>
              <tr className="border-b border-[#d8dcde] bg-white text-left text-xs font-semibold text-[#68737d]">
                <th className="px-4 py-2.5">Type</th>
                <th className="px-4 py-2.5">Content</th>
                <th className="px-4 py-2.5">Reason</th>
                <th className="px-4 py-2.5">Removed by</th>
                <th className="px-4 py-2.5">Removed</th>
                <th className="px-4 py-2.5 text-right"></th>
              </tr>
            </thead>
            <tbody>
              {removedItems.map((item: RemovedItem) => {
                return (
                  <React.Fragment key={`${item.kind}-${item.id}`}>
                    <tr className="hover:bg-[#f8f9f9]">
                      <td className="border-b border-[#e9ebed] px-4 py-3 align-top">
                        <span
                          className={`inline-block rounded-[10px] px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap ${
                            item.kind === 'post'
                              ? 'bg-[#e3f4fd] text-[#144a75]'
                              : 'bg-[#f1ecfb] text-[#4a3a7a]'
                          }`}
                        >
                          {item.kind === 'post' ? 'Post' : 'Comment'}
                        </span>
                      </td>
                      <td className="border-b border-[#e9ebed] px-4 py-3 align-top">
                        {item.kind === 'post' ? (
                          <div>
                            <span className="text-xs text-[#68737d]">
                              by {item.author_username},{' '}
                            </span>
                            <span className="font-medium text-[#333333]">{item.post_title}</span>
                          </div>
                        ) : (
                          <div>
                            <span className="text-xs text-[#68737d]">
                              by {item.author_username} on{' '}
                            </span>
                            <span className="font-medium text-[#333333]">
                              &ldquo;{item.post_title}&rdquo;
                            </span>
                          </div>
                        )}
                        <ExpandableContent text={item.body || item.excerpt} lines={4} className="mt-1.5" />
                      </td>
                      <td className="border-b border-[#e9ebed] px-4 py-3 align-top">
                        <span className="inline-block rounded-[10px] bg-[#ffeedb] px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap text-[#8c4a00]">
                          {REMOVAL_REASON_LABELS[item.reason] || item.reason}
                        </span>
                        {item.note && (
                          <div className="mt-1 text-xs text-[#68737d]">{item.note}</div>
                        )}
                      </td>
                      <td className="border-b border-[#e9ebed] px-4 py-3 text-xs text-[#333333] align-top">
                        {item.removed_by_username || '—'}
                      </td>
                      <td className="border-b border-[#e9ebed] px-4 py-3 text-xs text-[#68737d] align-top">
                        {timeAgo(item.removed_at)}
                      </td>
                      <td className="border-b border-[#e9ebed] px-4 py-3 text-right whitespace-nowrap align-middle">
                        {isLead && (
                          <button
                            type="button"
                            onClick={() => setRestoringTarget(item)}
                            className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9]"
                          >
                            Restore
                          </button>
                        )}
                      </td>
                    </tr>
                  </React.Fragment>
                );
              })}
              {removedItems.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-[#68737d]">
                    No removed content.
                  </td>
                </tr>
              )}
            </tbody>
          </table>

          <div className="flex items-center justify-between border-t border-[#e9ebed] px-4 py-3 text-xs text-[#68737d]">
            <span>
              Showing {removedItems.length > 0 ? (removedPage - 1) * 20 + 1 : 0}–
              {Math.min(removedPage * 20, removedTotal)} of {removedTotal}
            </span>
            <div className="flex gap-1.5">
              <button
                type="button"
                disabled={removedPage <= 1}
                onClick={() => setRemovedPage((p) => p - 1)}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:cursor-not-allowed disabled:opacity-45"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={removedPage >= removedPages}
                onClick={() => setRemovedPage((p) => p + 1)}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:cursor-not-allowed disabled:opacity-45"
              >
                Next
              </button>
            </div>
          </div>
        </div>
      )}

      <RemoveDialog
        target={removeTarget}
        open={removeTarget !== null}
        onOpenChange={(open) => {
          if (!open) setRemoveTarget(null);
        }}
      />

      <RemoveDialog
        targets={bulkTargets}
        open={bulkTargets.length > 0}
        onOpenChange={(open) => {
          if (!open) setBulkTargets([]);
        }}
        onSuccess={() => setSelected(new Set())}
      />

      <Dialog
        open={restoringTarget !== null}
        onOpenChange={(open) => {
          if (!open) setRestoringTarget(null);
        }}
      >
        <DialogContent className={`max-w-[460px] rounded-md border border-[#d8dcde] bg-white p-[22px_24px] text-[#333333] shadow-[0_10px_40px_rgba(0,0,0,0.2)] ${COMMUNITY_PORTAL_CLASS}`}>
          <DialogHeader className="p-0 pb-1">
            <DialogTitle className="text-[17px] font-semibold text-[#333333]">
              Restore this {restoringTarget?.kind}?
            </DialogTitle>
          </DialogHeader>

          <p className="mb-4 text-[13px] text-[#68737d]">
            This will make the {restoringTarget?.kind} visible again to everyone in the community.
          </p>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setRestoringTarget(null)}
              className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={restoreMutation.isPending}
              onClick={handleRestoreConfirm}
              className="inline-flex items-center rounded border border-[#00b0ff] bg-[#00b0ff] px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-[#0096d9] disabled:opacity-50"
            >
              Restore
            </button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
