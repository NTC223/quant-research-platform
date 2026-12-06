'use client';

import { PageHeader } from '../page-header';
import { formatVnDate, formatVnDateTime, vnDayEnd, vnDayStart } from '@/lib/vn-time';
import React, { useState } from 'react';

import { useAdminMe, useAuditLog, useStaff } from '@/lib/api/queries/admins';
import type { components } from '@/lib/api/schema';

type AuditEntryResponse = components['schemas']['AuditEntryResponse'];

const ACTION_OPTIONS = [
  'post.remove',
  'post.restore',
  'comment.remove',
  'comment.restore',
  'topic.create',
  'topic.update',
  'topic.delete',
  'faq_category.create',
  'faq_category.update',
  'faq_category.delete',
  'faq_article.create',
  'faq_article.update',
  'faq_article.delete',
  'request.reply',
  'request.solve',
  'request.status',
  'staff.grant',
  'staff.revoke',
];

function formatTime(isoString: string): string {
  if (!isoString) return '—';
  return formatVnDateTime(isoString);
}

function formatTarget(entry: AuditEntryResponse): string {
  const tType = entry.target_type;
  const tId = entry.target_id;
  if (!tId) return tType;

  const after = entry.after as Record<string, unknown> | null;
  const before = entry.before as Record<string, unknown> | null;
  const title = (after?.title as string) || (before?.title as string) || (after?.name as string);

  if (title) {
    return `${tType} “${title}”`;
  }
  return `${tType} #${tId}`;
}

export default function AdminAuditPage() {
  const { data: adminMe } = useAdminMe();
  const isLead = adminMe?.role === 'lead';

  const { data: staffData } = useStaff();
  const staffList = staffData?.items || [];

  const [selectedActorId, setSelectedActorId] = useState<number | undefined>(undefined);
  const [selectedRole, setSelectedRole] = useState<'moderator' | 'lead' | ''>('');
  const [selectedAction, setSelectedAction] = useState<string>('');
  const [since, setSince] = useState<string>('');
  const [until, setUntil] = useState<string>('');
  const [page, setPage] = useState<number>(1);
  const pageSize = 50;

  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set());

  const currentStaff = staffList.filter((s) => !s.revoked_at);
  const formerStaff = staffList.filter((s) => Boolean(s.revoked_at));

  const { data: auditData, isLoading } = useAuditLog({
    actor_user_id: isLead ? selectedActorId : undefined,
    actor_role: isLead && selectedRole ? selectedRole : undefined,
    action: selectedAction || undefined,
    since: vnDayStart(since),
    until: vnDayEnd(until),
    page,
    size: pageSize,
  });

  const toggleExpand = (id: number) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  const items = auditData?.items || [];
  const total = auditData?.total || 0;
  const totalPages = auditData?.pages || 1;

  const startItem = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const endItem = Math.min(page * pageSize, total);

  return (
    <div>
      <PageHeader
        title="Audit log"
        description={isLead ? 'Every action taken in the admin area.' : 'Your own actions in the admin area.'}
      />

      <div className="rounded border border-[#d8dcde] bg-white">
        <div className="flex flex-wrap items-center gap-2.5 border-b border-[#e9ebed] p-[12px_16px]">
          {isLead && (
            <>
              <select
                aria-label="Filter by actor"
                value={selectedActorId ?? ''}
                onChange={(e) => {
                  const val = e.target.value;
                  setSelectedActorId(val ? Number(val) : undefined);
                  setPage(1);
                }}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
              >
                <option value="">All people</option>
                <optgroup label="Current">
                  {currentStaff.map((st) => (
                    <option key={st.user_id} value={st.user_id}>
                      {st.username}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="Former">
                  {formerStaff.map((st) => (
                    <option key={st.user_id} value={st.user_id}>
                      {st.username}
                    </option>
                  ))}
                </optgroup>
              </select>

              <select
                aria-label="Filter by role at the time"
                value={selectedRole}
                onChange={(e) => {
                  setSelectedRole(e.target.value as 'moderator' | 'lead' | '');
                  setPage(1);
                }}
                className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
              >
                <option value="">All roles</option>
                <option value="lead">Team lead</option>
                <option value="moderator">Moderator</option>
              </select>
            </>
          )}

          <select
            aria-label="Filter by action"
            value={selectedAction}
            onChange={(e) => {
              setSelectedAction(e.target.value);
              setPage(1);
            }}
            className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
          >
            <option value="">All actions</option>
            {ACTION_OPTIONS.map((act) => (
              <option key={act} value={act}>
                {act}
              </option>
            ))}
          </select>

          <span className="text-xs text-[#68737d]">From</span>
          <input
            type="date"
            value={since}
            onChange={(e) => {
              setSince(e.target.value);
              setPage(1);
            }}
            className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
          />

          <span className="text-xs text-[#68737d]">to</span>
          <input
            type="date"
            value={until}
            onChange={(e) => {
              setUntil(e.target.value);
              setPage(1);
            }}
            className="rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
          />
        </div>

        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                Time (GMT+7)
              </th>
              <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                Actor
              </th>
              <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                Action
              </th>
              <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                Target
              </th>
              <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                Reason
              </th>
              <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]" />
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-xs text-[#68737d]">
                  Loading audit log...
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-xs text-[#68737d]">
                  No audit log entries found.
                </td>
              </tr>
            ) : (
              items.map((entry) => {
                const isExpanded = expandedIds.has(entry.id);
                return (
                  <React.Fragment key={entry.id}>
                    <tr className="hover:bg-[#f8f9f9]">
                      <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-xs text-[#68737d] whitespace-nowrap">
                        {formatTime(entry.created_at)}
                      </td>
                      <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-sm">
                        {entry.actor_kind === 'cli' ? (
                          <i className="text-[#68737d]">cli</i>
                        ) : (
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-semibold text-[#333333]">
                              {entry.actor_username || `user #${entry.actor_user_id}`}
                            </span>
                            {entry.actor_role_at_time === 'lead' ? (
                              <span className="inline-block rounded-[10px] bg-[#e3f4fd] px-2 py-0.5 text-[11px] font-semibold text-[#144a75] whitespace-nowrap">
                                Team lead
                              </span>
                            ) : entry.actor_role_at_time === 'moderator' ? (
                              <span className="inline-block rounded-[10px] bg-[#e9ebed] px-2 py-0.5 text-[11px] font-semibold text-[#333333] whitespace-nowrap">
                                Moderator
                              </span>
                            ) : null}
                          </div>
                        )}
                      </td>
                      <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-xs">
                        <code className="rounded bg-[#f4f5f6] px-1.5 py-0.5 font-mono text-xs text-[#333333]">
                          {entry.action}
                        </code>
                      </td>
                      <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-sm text-[#333333]">
                        {formatTarget(entry)}
                      </td>
                      <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-xs">
                        {entry.reason ? (
                          <span className="inline-block rounded-[10px] bg-[#ffeedb] px-2 py-0.5 text-[11px] font-semibold text-[#8c4a00] whitespace-nowrap">
                            {entry.reason}
                          </span>
                        ) : null}
                      </td>
                      <td
                        className="border-b border-[#e9ebed] px-4 py-3 align-middle text-right whitespace-nowrap"
                        style={{ display: 'table-cell' }}
                      >
                        <button
                          type="button"
                          className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9]"
                          onClick={() => toggleExpand(entry.id)}
                        >
                          {isExpanded ? 'Hide' : 'Details'}
                        </button>
                      </td>
                    </tr>
                    {isExpanded && (
                      <tr className="bg-[#f8f9f9]">
                        <td className="border-b border-[#e9ebed]" />
                        <td colSpan={5} className="border-b border-[#e9ebed] p-3">
                          <div className="grid grid-cols-2 gap-4">
                            <div>
                              <div className="mb-1 text-xs font-medium text-[#68737d]">Before</div>
                              <pre className="max-h-60 overflow-auto rounded border border-[#e9ebed] bg-white p-2 font-mono text-[11px] text-[#333333]">
                                {entry.before ? JSON.stringify(entry.before, null, 2) : 'null'}
                              </pre>
                            </div>
                            <div>
                              <div className="mb-1 text-xs font-medium text-[#68737d]">After</div>
                              <pre className="max-h-60 overflow-auto rounded border border-[#e9ebed] bg-white p-2 font-mono text-[11px] text-[#333333]">
                                {entry.after ? JSON.stringify(entry.after, null, 2) : 'null'}
                              </pre>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })
            )}
          </tbody>
        </table>

        <div className="flex items-center justify-between border-t border-[#e9ebed] p-[12px_16px] text-xs text-[#68737d]">
          <span>
            Showing {startItem}–{endItem} of {total}
          </span>
          <div className="flex gap-1.5">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-45 disabled:cursor-not-allowed"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => p + 1)}
              className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-45 disabled:cursor-not-allowed"
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
