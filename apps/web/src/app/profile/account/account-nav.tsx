'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import React from 'react';

import { cn } from '@/lib/utils';

export const ACCOUNT_NAV = [
  { label: 'Basic Details', href: '/profile/account/basic-details' },
  { label: 'Location', href: '/profile/account/location' },
  { label: 'Education', href: '/profile/account/education' },
  { label: 'Employment', href: '/profile/account/employment' },
  { label: 'Change Password', href: '/profile/account/change-password' },
] as const;

export function AccountNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Account sections" className="flex flex-col gap-2 text-[15px]">
      {ACCOUNT_NAV.map((item) => {
        const active = pathname === item.href;
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? 'page' : undefined}
            className={cn('text-[#6b7280]', active && 'font-bold text-[#111]')}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}
