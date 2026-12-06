'use client';

import { usePathname } from 'next/navigation';

import { CommunityHeader } from './community-header';
import { Navbar } from './navbar';

export function ConditionalNavbar() {
  const pathname = usePathname();
  if (pathname?.startsWith('/admins') || pathname?.startsWith('/community')) {
    return <CommunityHeader />;
  }
  return <Navbar />;
}
