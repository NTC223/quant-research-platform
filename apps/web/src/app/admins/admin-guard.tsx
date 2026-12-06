'use client';

import Link from 'next/link';
import React from 'react';

import { communityFont } from '@/app/community/community-font';
import { ErrorState } from '@/components/data/error-state';
import { useAdminMe } from '@/lib/api/queries/admins';

export interface AdminGuardProps {
  minRole?: 'moderator' | 'lead';
  children: React.ReactNode;
}

export function AdminGuard({ minRole = 'moderator', children }: AdminGuardProps) {
  const { data: adminMe, isLoading, isError, error, refetch } = useAdminMe();
  const status = (error as { status?: number } | null)?.status;
  const transient = isError && status !== undefined && ![401, 403, 404].includes(status);

  if (isLoading) {
    return (
      <div className={`flex min-h-[320px] items-center justify-center p-8 ${communityFont.className}`}>
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-[#00b0ff] border-t-transparent" />
      </div>
    );
  }

  if (transient) {
    return (
      <div className={`p-8 ${communityFont.className}`}>
        <ErrorState error={error} onRetry={() => refetch()} />
      </div>
    );
  }

  if (isError || !adminMe) {
    return (
      <div className={`min-h-screen bg-[#f8f9f9] flex items-center justify-center p-4 ${communityFont.className}`}>
        <div className="mx-auto my-20 max-w-[480px] text-center">
          <div className="mx-auto mb-3.5 flex h-[52px] w-[52px] items-center justify-center rounded-full bg-[#e9ebed] text-[22px]">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#68737d" strokeWidth="2">
              <rect x="5" y="11" width="14" height="10" rx="2" />
              <path d="M8 11V7a4 4 0 0 1 8 0v4" />
            </svg>
          </div>
          <h1 className="mb-1 text-[22px] font-semibold text-[#333333]">
            You don&apos;t have access to the admin area.
          </h1>
          <p className="mb-5 text-[13px] text-[#68737d]">
            This area is for community staff. If you think this is a mistake, contact your team lead.
          </p>
          <Link
            href="/community"
            className="inline-flex items-center gap-1.5 rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
          >
            Back to community
          </Link>
        </div>
      </div>
    );
  }

  if (minRole === 'lead' && adminMe.role !== 'lead') {
    return (
      <div className={`p-8 ${communityFont.className}`}>
        <div className="rounded border border-[#e9ebed] bg-white p-6 text-center">
          <h2 className="mb-2 text-[17px] font-semibold text-[#333333]">
            This page is for team leads only.
          </h2>
          <p className="mb-4 text-[13px] text-[#68737d]">
            You don&apos;t have permission to access this section.
          </p>
          <Link
            href="/admins"
            className="inline-flex items-center gap-1.5 rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
          >
            Back to overview
          </Link>
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
