'use client';

import { alphaStateOf, ALPHA_GROUPS, StateDot } from '@/components/pool-dag/status';
import { Input } from '@/components/ui/input';
import type { AlphaItem } from '@/lib/pool-dag';
import { cn } from '@/lib/utils';

export function AlphaList({
  items,
  total,
  query,
  onQuery,
  drawn,
  onPick,
}: {
  items: AlphaItem[];
  total: number;
  query: string;
  onQuery: (q: string) => void;
  drawn: number[];
  onPick: (alphaId: number) => void;
}) {
  return (
    <section aria-label="Alpha list" className="flex min-h-0 flex-col border-b lg:border-b-0 lg:border-r">
      <div className="border-b p-3">
        <Input
          type="search"
          value={query}
          onChange={(event) => onQuery(event.target.value)}
          placeholder="Search by name or id"
          aria-label="Search alphas"
          className="h-8 text-[13px]"
        />
      </div>
      <div className="max-h-64 min-h-0 flex-1 overflow-y-auto lg:max-h-none">
        {ALPHA_GROUPS.map(({ status, label }) => {
          const group = items.filter((i) => i.status === status);
          if (group.length === 0) return null;
          return (
            <div key={status}>
              <h3 className="bg-muted/60 px-3 py-1.5 text-xs font-semibold text-muted-foreground">
                {label} ({group.length})
              </h3>
              <ul>
                {group.map((alpha) => {
                  const active = drawn.includes(alpha.alpha_id);
                  return (
                    <li key={alpha.alpha_id}>
                      <button
                        type="button"
                        aria-pressed={active}
                        title={alpha.note || undefined}
                        onClick={() => onPick(alpha.alpha_id)}
                        className={cn(
                          'flex w-full items-center gap-2 border-l-[3px] px-3 py-2 text-left text-[13px] transition-colors',
                          active ? 'border-l-ring bg-accent font-semibold' : 'border-l-transparent hover:bg-accent/60'
                        )}
                      >
                        <StateDot state={alphaStateOf(alpha.status)} />
                        <span className="min-w-0 flex-1 truncate">{alpha.name}</span>
                        <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{alpha.node_count}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
        {items.length === 0 && <p className="p-3 text-[13px] text-muted-foreground">No alpha matches “{query}”.</p>}
        {total > items.length && (
          <p className="p-3 text-xs text-muted-foreground">
            Showing {items.length} of {total} alphas. Use the search box to narrow it down.
          </p>
        )}
      </div>
    </section>
  );
}
