import type { HealthResponse, HealthState, ServiceHealth } from '@/lib/api';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';


export type HealthView =
  | { status: 'loading' }
  | { status: 'error' }
  | { status: 'ok'; services: Record<string, ServiceHealth> };

export const HEALTH_MAX_STALE_MS = 60_000;

export function healthView(q: {
  data?: HealthResponse;
  isError: boolean;
  dataUpdatedAt: number;
  errorUpdatedAt: number;
}): HealthView {
  const stale = q.isError && q.errorUpdatedAt - q.dataUpdatedAt > HEALTH_MAX_STALE_MS;
  if (q.data && !stale) return { status: 'ok', services: q.data.services };
  return q.isError ? { status: 'error' } : { status: 'loading' };
}

const DOT_CLASS: Record<HealthState, string> = {
  up: 'bg-emerald-500',
  sleeping: 'bg-slate-400',
  degraded: 'bg-amber-400 animate-pulse',
  down: 'bg-red-500',
  unknown: 'border border-dashed border-muted-foreground',
};

const DOT_BASE = 'inline-block h-2.5 w-2.5 shrink-0 rounded-full';

export function HealthDot({ title, view, service }: { title: string; view: HealthView; service: string }) {
  if (view.status === 'loading') {
    return <Skeleton data-testid="health-dot-loading" className="ml-auto h-2.5 w-2.5 rounded-full" />;
  }
  const health: ServiceHealth | undefined =
    view.status === 'error' ? { state: 'unknown', detail: 'Health check unavailable' } : view.services[service];
  if (!health) return null;
  return (
    <span
      role="img"
      aria-label={`${title}: ${health.state}`}
      title={health.detail}
      data-state={health.state}
      className={cn(DOT_BASE, 'ml-auto', DOT_CLASS[health.state])}
    />
  );
}

const LEGEND: { state: HealthState; label: string }[] = [
  { state: 'up', label: 'Up' },
  { state: 'sleeping', label: 'Sleeping' },
  { state: 'degraded', label: 'Starting/partial' },
  { state: 'down', label: 'Down' },
];

export function HealthLegend() {
  return (
    <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
      {LEGEND.map(({ state, label }) => (
        <span key={state} className="inline-flex items-center gap-1">
          <span aria-hidden="true" className={cn(DOT_BASE, DOT_CLASS[state])} />
          {label}
        </span>
      ))}
    </div>
  );
}
