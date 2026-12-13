'use client';

import { AppShell } from '@/components/app-shell';
import { EmptyState } from '@/components/empty-state';
import { HealthLegend, healthView } from '@/components/health-dot';
import { ErrorAlert } from '@/components/iam/common';
import { ServiceTiles } from '@/components/service-tiles';
import { Skeleton } from '@/components/ui/skeleton';
import { IamError, useHealth, useMe } from '@/lib/api';

export default function Home() {
  const { data: me, error, isLoading } = useMe();
  const health = useHealth();
  const expired = error instanceof IamError && error.status === 401;

  return (
    <AppShell>
      <div className="space-y-4">
        {isLoading && (
          <div className="space-y-4">
            {Array.from({ length: 3 }, (_, i) => (
              <Skeleton key={i} className="h-20" />
            ))}
          </div>
        )}
        {expired && (
          <EmptyState
            title="Session expired"
            action={
              <a href="/oauth2/start" className="text-primary underline">
                Log in again
              </a>
            }
          />
        )}
        {error && !expired && (
          <ErrorAlert message={`Could not load information: ${error.message}`} />
        )}
        {me && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h1 className="text-[22px] font-semibold">Hello {me.username}</h1>
              <HealthLegend />
            </div>
            {me.tiles.length === 0 ? (
              <EmptyState
                title="You do not have access to any service"
                description="Ask an admin to attach a policy to you or your group."
              />
            ) : (
              <ServiceTiles tiles={me.tiles} health={healthView(health)} />
            )}
          </div>
        )}
      </div>
    </AppShell>
  );
}
