'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import React from 'react';

import { COMMUNITY_PORTAL_CLASS } from '@/app/community/community-font';
import { useAdminMe } from '@/lib/api/queries/admins';
import { AdminGuard } from './admin-guard';

function AdminsTabs() {
  const pathname = usePathname();
  const { data: adminMe } = useAdminMe();

  if (!adminMe) return null;

  const isLead = adminMe.role === 'lead';

  const navItems = [
    { href: '/admins', label: 'Overview', exact: true },
    { href: '/admins/moderation', label: 'Moderation' },
    { href: '/admins/requests', label: 'Requests' },
    { href: '/admins/topics', label: 'Topics' },
    { href: '/admins/faq', label: 'FAQ' },
    ...(isLead ? [{ href: '/admins/staff', label: 'Staff' }] : []),
    { href: '/admins/audit', label: 'Audit log' },
  ];

  return (
    <div className="shrink-0 border-t border-white/10 bg-black">
      <div className="mx-auto flex w-full max-w-[1160px] items-center justify-between gap-4 px-4">
        <nav className="flex gap-6 overflow-x-auto" id="nav" aria-label="Admin sections">
          {navItems.map((item) => {
            const active = item.exact
              ? pathname === item.href
              : pathname === item.href || pathname?.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? 'page' : undefined}
                className={`whitespace-nowrap border-b-2 py-3 text-sm transition-colors ${
                  active
                    ? 'border-[#00b0ff] font-semibold text-white'
                    : 'border-transparent text-[#c2c8cc] hover:text-white'
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </div>
  );
}

export default function AdminsLayout({ children }: { children: React.ReactNode }) {
  return (
    <AdminGuard minRole="moderator">
      <div
        className={`flex h-full min-h-0 flex-col overflow-clip bg-[#f8f9f9] text-[#333333] ${COMMUNITY_PORTAL_CLASS}`}
      >
        <AdminsTabs />
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          <main className="mx-auto w-full max-w-[1160px] min-w-0 px-4 pb-12 pt-7">{children}</main>
        </div>
      </div>
    </AdminGuard>
  );
}
