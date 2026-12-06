'use client';

import { PageHeader } from '../page-header';
import { formatVnDate, formatVnDateTime, vnDayEnd, vnDayStart } from '@/lib/vn-time';
import React, { useEffect, useState } from 'react';

import {
  useGrantModerator,
  useRevokeModerator,
  useStaff,
  useStaffCandidates,
} from '@/lib/api/queries/admins';
import type { components } from '@/lib/api/schema';
import { AdminGuard } from '../admin-guard';

type StaffResponse = components['schemas']['StaffResponse'];

function formatDate(isoString: string | null | undefined): string {
  if (!isoString) return '—';
  return formatVnDate(isoString);
}

export default function AdminStaffPage() {
  const { data: staffData, isLoading: isStaffLoading } = useStaff();
  const grantModerator = useGrantModerator();
  const revokeModerator = useRevokeModerator();

  const [searchQuery, setSearchQuery] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');
  const [confirmRevokeStaff, setConfirmRevokeStaff] = useState<StaffResponse | null>(null);
  const [expandedHistoryIds, setExpandedHistoryIds] = useState<Set<number>>(new Set());

  const toggleHistory = (userId: number) => {
    setExpandedHistoryIds((prev) => {
      const next = new Set(prev);
      if (next.has(userId)) {
        next.delete(userId);
      } else {
        next.add(userId);
      }
      return next;
    });
  };

  useEffect(() => {
    const trimmed = searchQuery.trim();
    if (trimmed.length < 2) {
      return;
    }
    const timer = setTimeout(() => {
      setDebouncedQuery(trimmed);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  const { data: candidatesData, isFetching: isSearching } = useStaffCandidates(debouncedQuery);

  const handleSearchChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const val = e.target.value;
    setSearchQuery(val);
    if (val.trim().length < 2) {
      setDebouncedQuery('');
    }
  };

  const handleImmediateSearch = () => {
    const trimmed = searchQuery.trim();
    setDebouncedQuery(trimmed.length >= 2 ? trimmed : '');
  };

  const handleMakeModerator = async (userId: number) => {
    await grantModerator.mutateAsync({ user_id: userId });
  };

  const handleConfirmRevoke = async () => {
    if (!confirmRevokeStaff) return;
    await revokeModerator.mutateAsync(confirmRevokeStaff.user_id);
    setConfirmRevokeStaff(null);
  };

  const staffItems = staffData?.items || [];
  const candidateItems = candidatesData?.items || [];

  return (
    <AdminGuard minRole="lead">
      <div>
        <PageHeader
          title="Staff"
          description="People who can work in the admin area. Team leads are assigned by the platform team."
        />

        <div className="mb-4 rounded border border-[#d8dcde] bg-white p-4">
          <div className="flex items-center gap-2.5">
            <input
              type="text"
              placeholder="Search users by username or email…"
              value={searchQuery}
              onChange={handleSearchChange}
              className="flex-1 rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            />
            <button
              type="button"
              className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-[7px] text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
              onClick={handleImmediateSearch}
            >
              Search
            </button>
          </div>
          <div className="mt-1.5 text-xs text-[#68737d]">
            Users must sign in to the web app once before they can be added.
          </div>

          {debouncedQuery.length >= 2 && (
            <div className="mt-2.5 border-t border-[#e9ebed] pt-2.5">
              {isSearching ? (
                <div className="py-2 text-xs text-[#68737d]">Searching users...</div>
              ) : candidateItems.length === 0 ? (
                <div className="py-2 text-xs text-[#68737d]">No matching users found.</div>
              ) : (
                <table className="w-full border-collapse">
                  <tbody>
                    {candidateItems.map((c) => (
                      <tr key={c.user_id} className="hover:bg-[#f8f9f9]">
                        <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-sm">
                          <b className="text-[#333333]">{c.username}</b>
                          <div className="text-xs text-[#68737d]">{c.email}</div>
                        </td>
                        <td
                          className="border-b border-[#e9ebed] px-4 py-3 align-middle text-right whitespace-nowrap"
                          style={{ display: 'table-cell' }}
                        >
                          {c.active_role === 'lead' ? (
                            <span className="inline-block rounded-[10px] bg-[#e3f4fd] px-2 py-0.5 text-[11px] font-semibold text-[#144a75] whitespace-nowrap">
                              Team lead
                            </span>
                          ) : c.active_role === 'moderator' ? (
                            <span className="inline-block rounded-[10px] bg-[#e9ebed] px-2 py-0.5 text-[11px] font-semibold text-[#333333] whitespace-nowrap">
                              Moderator
                            </span>
                          ) : (
                            <button
                              type="button"
                              disabled={grantModerator.isPending}
                              className="inline-flex items-center rounded border border-[#00b0ff] bg-[#00b0ff] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#0096d9] disabled:opacity-50"
                              onClick={() => handleMakeModerator(c.user_id)}
                            >
                              Make moderator
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>

        <div className="rounded border border-[#d8dcde] bg-white">
          <table className="w-full table-fixed border-collapse">
            <thead>
              <tr>
                <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  User
                </th>
                <th className="w-[130px] bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  Role
                </th>
                <th className="w-[150px] bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  Granted by
                </th>
                <th className="w-[110px] bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  Granted
                </th>
                <th className="w-[110px] bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  Revoked
                </th>
                <th className="w-[280px] bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]" />
              </tr>
            </thead>
            <tbody>
              {isStaffLoading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-[#68737d]">
                    Loading staff...
                  </td>
                </tr>
              ) : staffItems.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-[#68737d]">
                    No staff members found.
                  </td>
                </tr>
              ) : (
                staffItems.map((staff) => {
                  const isRevoked = Boolean(staff.revoked_at);
                  const isLead = staff.role === 'lead';
                  const isMod = staff.role === 'moderator';
                  const terms = staff.terms || [];
                  const hasTerms = terms.length > 0;
                  const isExpanded = expandedHistoryIds.has(staff.user_id);

                  return (
                    <React.Fragment key={staff.user_id}>
                      <tr className="hover:bg-[#f8f9f9]">
                        <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-sm">
                          <b className="text-[#333333]">{staff.username}</b>
                          <div className="text-xs text-[#68737d]">{staff.full_name || staff.email}</div>
                        </td>
                        <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-xs">
                          {isRevoked ? (
                            <span className="inline-block rounded-[10px] bg-[#fbe9eb] px-2 py-0.5 text-[11px] font-semibold text-[#cc3340] whitespace-nowrap">
                              Revoked
                            </span>
                          ) : isLead ? (
                            <span className="inline-block rounded-[10px] bg-[#e3f4fd] px-2 py-0.5 text-[11px] font-semibold text-[#144a75] whitespace-nowrap">
                              Team lead
                            </span>
                          ) : (
                            <span className="inline-block rounded-[10px] bg-[#e9ebed] px-2 py-0.5 text-[11px] font-semibold text-[#333333] whitespace-nowrap">
                              Moderator
                            </span>
                          )}
                        </td>
                        <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-xs text-[#68737d]">
                          {staff.granted_by_username || (isLead ? 'Platform team' : '—')}
                        </td>
                        <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-xs text-[#68737d]">
                          {formatDate(staff.granted_at)}
                        </td>
                        <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-xs text-[#68737d]">
                          {formatDate(staff.revoked_at)}
                        </td>
                        <td
                          className="border-b border-[#e9ebed] px-4 py-3 align-middle text-right whitespace-nowrap"
                          style={{ display: 'table-cell' }}
                        >
                          <div className="flex items-center justify-end gap-2">
                            <div className="w-[104px]">
                              {hasTerms && (
                                <button
                                  type="button"
                                  className="inline-flex w-full items-center justify-center rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9]"
                                  onClick={() => toggleHistory(staff.user_id)}
                                >
                                  History ({terms.length})
                                </button>
                              )}
                            </div>
                            <div className="w-[128px]">
                              {isLead ? null : isMod && !isRevoked ? (
                                <button
                                  type="button"
                                  className="inline-flex w-full items-center justify-center rounded border border-[#e9b6bb] bg-white px-2.5 py-1 text-xs font-medium text-[#cc3340] hover:bg-[#fbe9eb]"
                                  onClick={() => setConfirmRevokeStaff(staff)}
                                >
                                  Revoke
                                </button>
                              ) : (
                                <button
                                  type="button"
                                  disabled={grantModerator.isPending}
                                  className="inline-flex w-full items-center justify-center rounded border border-[#00b0ff] bg-[#00b0ff] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#0096d9] disabled:opacity-50"
                                  onClick={() => handleMakeModerator(staff.user_id)}
                                >
                                  Make moderator
                                </button>
                              )}
                            </div>
                          </div>
                        </td>
                      </tr>
                      {isExpanded && (
                        <tr className="bg-[#f8f9f9]">
                          <td colSpan={6} className="border-b border-[#e9ebed] px-6 py-3">
                            <div className="rounded border border-[#e9ebed] bg-white p-3">
                              <table className="w-full border-collapse text-xs">
                                <thead>
                                  <tr className="border-b border-[#e9ebed] text-[#68737d]">
                                    <th className="py-1.5 text-left font-semibold">From</th>
                                    <th className="py-1.5 text-left font-semibold">To</th>
                                    <th className="py-1.5 text-left font-semibold">Role</th>
                                    <th className="py-1.5 text-left font-semibold">Granted by</th>
                                    <th className="py-1.5 text-left font-semibold">Revoked by</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {terms.map((term) => (
                                    <tr key={term.id} className="border-b border-[#f0f2f4] last:border-0 hover:bg-[#fcfcfc]">
                                      <td className="py-1.5 text-[#333333]">{formatDate(term.granted_at)}</td>
                                      <td className="py-1.5 text-[#333333]">
                                        {term.revoked_at ? (
                                          formatDate(term.revoked_at)
                                        ) : (
                                          <span className="inline-block rounded-[10px] bg-[#e3f4fd] px-2 py-0.5 text-[11px] font-semibold text-[#144a75]">
                                            Active
                                          </span>
                                        )}
                                      </td>
                                      <td className="py-1.5 text-[#333333]">
                                        {term.role === 'lead' ? 'Team lead' : 'Moderator'}
                                      </td>
                                      <td className="py-1.5 text-[#68737d]">
                                        {term.granted_by_username || (term.role === 'lead' ? 'Platform team' : '—')}
                                      </td>
                                      <td className="py-1.5 text-[#68737d]">
                                        {term.revoked_by_username || '—'}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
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
        </div>

        {confirmRevokeStaff && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35">
            <div className="w-[420px] max-w-[92vw] rounded-md bg-white p-[22px_24px] shadow-2xl">
              <h3 className="mb-1 text-[17px] font-semibold text-[#333333]">Revoke moderator access?</h3>
              <p className="mb-4 text-xs text-[#68737d]">
                Are you sure you want to revoke moderator permissions for <b>{confirmRevokeStaff.username}</b>? Their access will end immediately.
              </p>
              <div className="mt-4 flex justify-end gap-2">
                <button
                  type="button"
                  className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
                  onClick={() => setConfirmRevokeStaff(null)}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={revokeModerator.isPending}
                  className="inline-flex items-center rounded border border-[#e9b6bb] bg-[#cc3340] px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-[#b02a35] disabled:opacity-50"
                  onClick={handleConfirmRevoke}
                >
                  Revoke
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </AdminGuard>
  );
}
