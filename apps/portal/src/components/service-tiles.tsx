import { Layers } from 'lucide-react';

import { HealthDot, type HealthView } from '@/components/health-dot';
import type { Tile } from '@/lib/api';
import { groupTiles, SERVICE_META } from '@/lib/services';

export function ServiceTiles({ tiles: allTiles, health }: { tiles: Tile[]; health?: HealthView }) {
  return (
    <div data-testid="tiles" className="space-y-4">
      {groupTiles(allTiles).map(({ stratum, tiles }) => (
        <section
          key={stratum.key}
          aria-labelledby={`stratum-${stratum.key}`}
          className="grid gap-3 rounded-lg border bg-card p-4 md:grid-cols-[12rem_1fr]"
        >
          <h2
            id={`stratum-${stratum.key}`}
            className="text-sm font-semibold"
          >
            {stratum.label}
          </h2>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {tiles.map((t) => {
              const meta = SERVICE_META[t.service];
              const Icon = meta?.icon ?? Layers;
              return (
                <a
                  key={t.service}
                  href={t.url}
                target="_blank"
                rel="noopener noreferrer"
                  className="block rounded-md border p-3 transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <div className="flex items-center gap-2">
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span className="font-semibold">{t.title}</span>
                    {health ? <HealthDot title={t.title} service={t.service} view={health} /> : null}
                  </div>
                  {meta?.description ? (
                    <p className="mt-1 text-sm text-muted-foreground">
                      {meta.description}
                    </p>
                  ) : null}
                  <p className="mt-1 text-xs text-muted-foreground">
                    {new URL(t.url).host}
                  </p>
                </a>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}
