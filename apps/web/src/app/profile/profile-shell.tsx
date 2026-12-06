'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import React from 'react';

import { useProfile } from '@/lib/api/queries/profile';
import { cn } from '@/lib/utils';

const TABS = [
  { key: 'performance', title: 'Performance', sub: 'User Metrics', href: '/profile/performance', bar: 'border-[#4dd0e1]' },
  { key: 'account', title: 'Account', sub: 'User Details', href: '/profile/account/basic-details', bar: 'border-[#4caf50]' },
] as const;

export function ProfileShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() ?? '';
  const { data: profile } = useProfile();

  return (
    <div className="min-h-full bg-[#343d4f] px-4 pb-10 pt-4">
      <div className="mx-auto max-w-[1280px]">
        <div className="flex flex-wrap items-stretch rounded-sm bg-white">
          <div className="border-r border-[#e8eaed] px-6 py-4">
            <div className="text-2xl text-[#333]">User ID: {profile?.public_id ?? '…'}</div>
            {profile && (
              <Link
                href={`/community/users/${profile.username}`}
                className="mt-2 inline-block rounded-sm bg-[#1e88e5] px-2 py-1 text-[11px] font-semibold text-white"
              >
                View my public profile
              </Link>
            )}
          </div>
          {TABS.map((tab) => {
            const active = pathname.startsWith(`/profile/${tab.key}`);
            return (
              <Link
                key={tab.key}
                href={tab.href}
                aria-current={active ? 'page' : undefined}
                className={cn('border-l-4 px-4 py-3 text-sm', tab.bar, active && 'bg-[#ebecf0]')}
              >
                <div className="font-semibold text-[#333]">{tab.title}</div>
                <div className="mt-2 text-[#555]">{tab.sub}</div>
              </Link>
            );
          })}
        </div>
        <div className="mt-6">{children}</div>
      </div>
    </div>
  );
}
