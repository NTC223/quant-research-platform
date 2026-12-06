import type { NightSummary, StoppedBatch } from '@/lib/pool-dag';

function Tile({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: string }) {
  return (
    <div className="min-w-0 rounded border bg-card px-4 py-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-0.5 text-2xl font-semibold tabular-nums" style={tone ? { color: tone } : undefined}>
        {value}
      </p>
      {note && <p className="mt-0.5 truncate text-xs text-muted-foreground" title={note}>{note}</p>}
    </div>
  );
}

function stoppedNote(stopped: StoppedBatch | undefined): string | undefined {
  if (!stopped) return undefined;
  const where = stopped.batch_no === null ? 'shared-node stage stopped' : `batch ${stopped.batch_no} stopped`;
  return `${where}, ${stopped.not_run_count} nodes not run`;
}

export function StoppedBatchErrors({ batches }: { batches: StoppedBatch[] }) {
  const withError = batches.filter((batch) => batch.error);
  if (withError.length === 0) return null;
  return (
    <div className="space-y-1 rounded border border-[#f3c6c1] bg-[#fde7e5] p-2 text-xs text-[#a3261c]">
      {withError.map((batch) => (
        <p key={`${batch.run_no}-${batch.batch_no}`} className="break-words">
          {batch.batch_no === null ? 'Shared-node stage' : `Batch ${batch.batch_no}`} stopped: {batch.error}
        </p>
      ))}
    </div>
  );
}

export function StatTiles({ summary }: { summary: NightSummary }) {
  const { alpha_counts: alphas, node_counts: nodes } = summary;
  const totalAlphas = alphas.failed + alphas.waiting + alphas.pending + alphas.done;
  const families = Object.keys(summary.waiting_families);
  return (
    <section aria-label="Night statistics" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      <Tile label="Alpha" value={String(totalAlphas)} note={`${alphas.failed} failed, ${alphas.waiting} waiting`} />
      <Tile label="Computed nodes" value={String(nodes.computed)} note={nodes.pending > 0 ? `${nodes.pending} pending` : undefined} />
      <Tile
        label="Nodes waiting for data"
        value={String(nodes.waiting)}
        tone={nodes.waiting > 0 ? '#a87a10' : undefined}
        note={families.length > 0 ? families.join(', ') : undefined}
      />
      <Tile
        label="Failed nodes"
        value={String(nodes.failed)}
        tone={nodes.failed > 0 ? '#d0392b' : undefined}
        note={stoppedNote(summary.stopped_batches[0])}
      />
      <Tile
        label="Saved by merging"
        value={`${Math.round(summary.saving_ratio * 100)}%`}
        note={`${summary.merged_nodes} / ${summary.unmerged_nodes} node`}
      />
    </section>
  );
}
