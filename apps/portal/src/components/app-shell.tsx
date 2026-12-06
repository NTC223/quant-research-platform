'use client';

import { ChevronRight, Menu, X } from 'lucide-react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import * as React from 'react';
import type { ReactNode } from 'react';

import { ThemeToggle } from '@/components/theme-toggle';
import { type Me, useMe } from '@/lib/api';
import { cn } from '@/lib/utils';

export const LOGOUT_HREF =
  '/oauth2/sign_out?rd=' +
  encodeURIComponent('https://login.sunstack.org/realms/internal/protocol/openid-connect/logout');

function safeDecode(seg: string): string {
  try {
    return decodeURIComponent(seg);
  } catch {
    return seg;
  }
}

const FIXED_LABELS: Record<string, string> = {
  iam: 'IAM',
  'pool-dag': 'Pool DAG',
  users: 'Users',
  groups: 'Groups',
  policies: 'Policies',
  simulator: 'Simulator',
  audit: 'Audit Log',
};

export function breadcrumbs(pathname: string | null): { label: string; href: string }[] {
  if (!pathname || pathname === '/' || pathname.trim() === '') {
    return [];
  }

  const segments = pathname.split('/').filter(Boolean);
  if (segments.length === 0) {
    return [];
  }

  let accumulatedHref = '';
  return segments.map((seg, index) => {
    accumulatedHref += `/${seg}`;

    let label: string;
    if (index > 0 && segments[index - 1] === 'users') {
      label = 'Details';
    } else if (index > 0 && (segments[index - 1] === 'groups' || segments[index - 1] === 'policies')) {
      label = safeDecode(seg);
    } else if (FIXED_LABELS[seg]) {
      label = FIXED_LABELS[seg];
    } else {
      label = safeDecode(seg);
    }

    return { label, href: accumulatedHref };
  });
}

export interface PortalNavItem {
  href: string;
  label: string;
  requires?: keyof Me['can'];
  exact?: boolean;
}

export const PORTAL_NAV: { group: string | null; items: PortalNavItem[] }[] = [
  { group: null, items: [{ href: '/', label: 'Home', exact: true }] },
  { group: 'Operations', items: [{ href: '/pool-dag', label: 'Pool DAG' }] },
  { group: 'Administration', items: [{ href: '/iam', label: 'IAM', requires: 'view' }] },
];

export const SIDEBAR_ITEM =
  'flex items-center justify-between border-l-[3px] px-5 py-2.5 text-sm transition-colors';
export const SIDEBAR_ITEM_ACTIVE = 'border-l-[#00b0ff] bg-white/[0.08] font-semibold text-white';
export const SIDEBAR_ITEM_IDLE =
  'border-l-transparent text-[#c2c8cc] hover:bg-white/[0.06] hover:text-white';

function isActive(item: PortalNavItem, pathname: string | null): boolean {
  if (!pathname) return false;
  return item.exact ? pathname === item.href : pathname === item.href || pathname.startsWith(`${item.href}/`);
}

export function AppShell({ sidebar, children }: { sidebar?: ReactNode; children: ReactNode }) {
  const pathname = usePathname();
  const { data: me } = useMe();
  const crumbs = breadcrumbs(pathname);
  const [mobileOpen, setMobileOpen] = React.useState(false);

  return (
    <div className="min-h-screen bg-background md:flex">
      <div className="flex h-12 items-center justify-between bg-black px-4 text-white md:hidden">
        <Link href="/" className="font-bold tracking-[0.2px] text-white">
          sunstack
        </Link>
        <button
          type="button"
          className="p-1 text-[#c2c8cc] hover:text-white"
          aria-expanded={mobileOpen}
          aria-label={mobileOpen ? 'Close navigation' : 'Open navigation'}
          onClick={() => setMobileOpen(!mobileOpen)}
        >
          {mobileOpen ? <X className="h-5 w-5" aria-hidden="true" /> : <Menu className="h-5 w-5" aria-hidden="true" />}
        </button>
      </div>
      <aside
        className={cn(
          'w-full shrink-0 flex-col bg-black text-white md:sticky md:top-0 md:flex md:h-screen md:w-[232px] md:overflow-y-auto',
          mobileOpen ? 'flex' : 'hidden'
        )}
      >
        <div className="hidden p-[20px_20px_16px] font-bold tracking-[0.2px] md:block">
          <Link href="/" className="text-white">
            sunstack
          </Link>
          <small className="mt-0.5 block text-[11px] font-medium text-[#c2c8cc]">Internal Portal</small>
        </div>
        <nav className="flex flex-col gap-3" aria-label="Portal navigation">
          {PORTAL_NAV.map((section) => {
            const items = section.items.filter((item) => !item.requires || me?.can[item.requires]);
            if (items.length === 0) return null;
            return (
              <div key={section.group ?? 'root'} className="flex flex-col">
                {section.group && (
                  <p className="px-5 pb-1 text-[11px] font-medium text-[#8b949b]">{section.group}</p>
                )}
                {items.map((item) => {
                  const active = isActive(item, pathname);
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      aria-current={active ? 'page' : undefined}
                      className={cn(SIDEBAR_ITEM, active ? SIDEBAR_ITEM_ACTIVE : SIDEBAR_ITEM_IDLE)}
                    >
                      {item.label}
                    </Link>
                  );
                })}
              </div>
            );
          })}
          {sidebar}
        </nav>
        <div className="mt-auto border-t border-white/[0.12] p-[16px_20px] text-xs text-[#c2c8cc]">
          {me && (
            <>
              <b className="block text-[13px] text-white">{me.username}</b>
              {me.email && <span className="block truncate">{me.email}</span>}
            </>
          )}
          <div className="mt-2.5 flex items-center justify-between gap-2">
            <a href={LOGOUT_HREF} className="text-[#c2c8cc] hover:text-white hover:underline">
              Log out
            </a>
            <ThemeToggle className="h-7 w-7 text-[#c2c8cc] hover:bg-white/[0.08] hover:text-white" />
          </div>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-4 md:p-[28px_32px_48px]">
        {crumbs.length > 1 && (
          <nav aria-label="Breadcrumb" className="mb-3 hidden min-w-0 items-center gap-1.5 text-xs text-muted-foreground sm:flex">
            {crumbs.map((crumb, idx) => {
              const isLast = idx === crumbs.length - 1;
              return (
                <React.Fragment key={crumb.href}>
                  {idx > 0 && <ChevronRight className="h-3 w-3 shrink-0" aria-hidden="true" />}
                  {isLast ? (
                    <span aria-current="page" className="truncate text-foreground">
                      {crumb.label}
                    </span>
                  ) : (
                    <Link href={crumb.href} className="hover:text-foreground">
                      {crumb.label}
                    </Link>
                  )}
                </React.Fragment>
              );
            })}
          </nav>
        )}
        <div className="mx-auto w-full max-w-[1180px]">{children}</div>
      </main>
    </div>
  );
}
