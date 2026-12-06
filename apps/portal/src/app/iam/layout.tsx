'use client';

import { AppShell } from '@/components/app-shell';
import { EmptyState } from '@/components/empty-state';
import { IamSidebar } from '@/components/iam/iam-sidebar';
import { Skeleton } from '@/components/ui/skeleton';
import { useMe } from '@/lib/api';

export default function IamLayout({ children }: { children: React.ReactNode }) {
  const { data: me, isLoading } = useMe();
  return (
    <AppShell sidebar={<IamSidebar />}>
      <div className="space-y-4">
        {isLoading && <Skeleton className="h-8 w-64" />}
        {me && !me.can.view && (
          <div role="alert">
            <EmptyState title="You do not have permission to view the IAM pages (iam:View)." />
          </div>
        )}
        {me?.can.view && children}
      </div>
    </AppShell>
  );
}
