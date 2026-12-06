'use client';

import { NativeSelect } from '@/components/ui/native-select';
import type { NightItem, NightSummary } from '@/lib/pool-dag';

const NIGHT_STATE: Record<string, string> = {
  open: 'open',
  finalizing: 'finalizing',
  closed: 'closed',
};

function clock(iso: string): string {
  return new Intl.DateTimeFormat('en-GB', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(iso));
}

function summaryLine(s: NightSummary): string {
  const parts = [`Night ${NIGHT_STATE[s.state] ?? s.state}`];
  if (s.current_run_no !== null) parts.push(`run ${s.current_run_no}`);
  if (s.batches_total > 0) parts.push(`${s.batches_done}/${s.batches_total} batches done`);
  const waiting = Object.keys(s.waiting_families);
  if (waiting.length > 0) parts.push(`waiting for ${waiting.join(', ')}`);
  if (s.updated_at) parts.push(`updated ${clock(s.updated_at)}`);
  return `${parts.join(', ')}.`;
}

export function NightHeader({
  nights,
  value,
  onChange,
  summary,
}: {
  nights: NightItem[];
  value: string | null;
  onChange: (d: string) => void;
  summary: NightSummary | undefined;
}) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0">
        <h1 className="text-[22px] font-semibold">Pool DAG</h1>
        <p className="text-[13px] text-muted-foreground">
          {summary ? summaryLine(summary) : 'Which alphas share which nodes, how far the night has progressed, and where failures occurred.'}
        </p>
        {summary?.held && (
          <p className="mt-1 text-[13px] font-medium text-[#7a5300] dark:text-warning">
            Catalog on hold{summary.held_reason ? `: ${summary.held_reason}` : ''}
          </p>
        )}
      </div>
      <NativeSelect
        aria-label="Select night"
        className="h-8 shrink-0 text-[13px]"
        value={value ?? ''}
        onChange={(event) => onChange(event.target.value)}
      >
        {nights.map((night) => (
          <option key={night.session_d} value={night.session_d}>
            {night.session_d} ({NIGHT_STATE[night.state] ?? night.state})
          </option>
        ))}
      </NativeSelect>
    </div>
  );
}
