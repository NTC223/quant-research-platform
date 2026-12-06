'use client';

import { useRouter } from 'next/navigation';
import { useEffect } from 'react';

import { useAdminMe } from '@/lib/api/queries/admins';

export default function HomePage() {
  const router = useRouter();
  const { data: adminMe, isLoading, isError } = useAdminMe();

  useEffect(() => {
    if (isLoading) return;
    router.replace(adminMe && !isError ? '/admins' : '/simulate');
  }, [adminMe, isLoading, isError, router]);

  return null;
}
