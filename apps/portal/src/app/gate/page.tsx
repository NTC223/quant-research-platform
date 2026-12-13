'use client';

import { useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useMemo, useRef, useState } from 'react';

import { AppShell } from '@/components/app-shell';
import { EmptyState } from '@/components/empty-state';
import { ErrorAlert } from '@/components/iam/common';
import { healthView } from '@/components/health-dot';
import { ServiceTiles } from '@/components/service-tiles';
import { Skeleton } from '@/components/ui/skeleton';
import { IamError, useHealth, useMe } from '@/lib/api';
import { findTile, isPortalHost, markRedirect, parseRd, shouldAutoRedirect } from '@/lib/gate';
import { serviceTitleForHost } from '@/lib/services';

function GateContent() {
  const params = useSearchParams();
  const rawRd = params.get('rd');
  const rd = useMemo(() => parseRd(rawRd), [rawRd]);
  const { data: me, error, isLoading } = useMe();
  const health = useHealth();
  const expired = error instanceof IamError && error.status === 401;
  const [mode, setMode] = useState<'redirect' | 'retry' | null>(null);
  const decided = useRef(false);

  const tile = me && rd ? findTile(me.tiles, rd) : undefined;
  const forward = Boolean(me && rd && (tile || isPortalHost(rd)));

  useEffect(() => {
    if (!forward || !rd || decided.current) return;
    decided.current = true;
    let storage: Storage | null = null;
    try {
      storage = window.sessionStorage;
    } catch {
      storage = null;
    }
    const now = Date.now();
    if (shouldAutoRedirect(storage, rd, now)) {
      markRedirect(storage, rd, now);
      setMode('redirect');
      window.location.assign(rd.href);
    } else {
      setMode('retry');
    }
  }, [forward, rd]);

  const name = rd ? (tile?.title ?? serviceTitleForHost(rd.host)) : '';

  return (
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
      {error && !expired && <ErrorAlert message={`Could not load information: ${error.message}`} />}
      {me && forward && rd && mode === 'redirect' && (
        <p className="text-muted-foreground">Redirecting to {name}…</p>
      )}
      {me && forward && rd && mode === 'retry' && (
        <div className="space-y-2">
          <p>
            The system just denied {name} even though you have access. Try again in a few seconds; if it keeps failing, contact an admin.
          </p>
          <a href={rd.href} className="text-primary underline">
            Try again
          </a>
        </div>
      )}
      {me && !forward && (
        <div className="space-y-4">
          {rd ? (
            <>
              <h1 className="text-2xl font-bold">You do not have access to {name}</h1>
              <p className="text-muted-foreground">
                Ask an admin to attach a policy to you or your group. You currently have access to the services
                below.
              </p>
            </>
          ) : (
            <h1 className="text-2xl font-bold">Hello {me.username}</h1>
          )}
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
  );
}

export default function GatePage() {
  return (
    <AppShell>
      <Suspense fallback={<Skeleton className="h-20" />}>
        <GateContent />
      </Suspense>
    </AppShell>
  );
}
