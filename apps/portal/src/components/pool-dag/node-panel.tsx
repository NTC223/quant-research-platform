'use client';

import { ErrorAlert, errorText } from '@/components/iam/common';
import { alphaStateOf, StatePill } from '@/components/pool-dag/status';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { NODE_ALPHA_PAGE_SIZE, type AlphaItem, type NodeDetail, type StoppedBatch } from '@/lib/pool-dag';

const MAX_DRAWN = 4;

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3 border-b border-border/60 py-1.5 text-[13px] last:border-b-0">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-right font-medium">{value}</dd>
    </div>
  );
}

function stoppedText(stopped: StoppedBatch): string {
  const where = stopped.batch_no === null ? 'Shared-node stage of phase A stopped' : `Not run because batch ${stopped.batch_no} stopped`;
  return stopped.failed_node_label ? `${where} at ${stopped.failed_node_label}` : where;
}

function NodeBody({
  detail,
  drawn,
  onDrawWith,
  alphaOffset,
  onAlphaOffset,
}: {
  detail: NodeDetail;
  drawn: number[];
  onDrawWith: (alphaId: number) => void;
  alphaOffset: number;
  onAlphaOffset: (offset: number) => void;
}) {
  const families = Object.entries(detail.waiting_on.families ?? {});
  const fields = detail.waiting_on.fields ?? [];
  return (
    <div className="space-y-3">
      <div>
        <p className="break-words text-sm font-semibold">{detail.label}</p>
        <p className="mt-1">
          <StatePill state={detail.state} kind={detail.kind} />
        </p>
      </div>
      {detail.error && (
        <div className="rounded border border-[#f3c6c1] bg-[#fde7e5] p-2 text-xs text-[#a3261c]">
          <p className="break-words">{detail.error}</p>
        </div>
      )}
      {detail.state === 'waiting' && (
        <div className="space-y-1 rounded border border-[#f0dcae] bg-[#fff1d6] p-2 text-xs text-[#7a5300]">
          {families.map(([family, ready]) => (
            <p key={family}>
              Waiting for {family}, data available up to {ready ?? 'no data yet'}
            </p>
          ))}
          {fields.length > 0 && <p className="break-words">Field: {fields.join(', ')}</p>}
        </div>
      )}
      {detail.state === 'not_run' && detail.stopped_by && (
        <div className="space-y-1 rounded border bg-muted p-2 text-xs text-muted-foreground">
          <p>{stoppedText(detail.stopped_by)}</p>
          {detail.stopped_by.error && <p className="break-words text-[#a3261c]">{detail.stopped_by.error}</p>}
        </div>
      )}
      {detail.state === 'pending' && (
        <p className="text-xs text-muted-foreground">This node has no status yet: its batch has not started, or the night ran before status recording existed.</p>
      )}
      <dl>
        <Row label="Run" value={detail.run_no ?? 'none yet'} />
        <Row label="Batch" value={detail.batch_no ?? (detail.run_no === null ? 'none yet' : 'shared node')} />
        <Row label="Node cha" value={detail.parent_ids.length} />
        <Row label="Sharing alphas" value={detail.shared_count} />
      </dl>
      <div>
        <h4 className="mb-1 text-xs font-semibold text-muted-foreground">Alphas using this node</h4>
        <ul>
          {detail.alphas.map((alpha) => {
            const isDrawn = drawn.includes(alpha.alpha_id);
            return (
              <li key={alpha.alpha_id} className="flex items-center justify-between gap-2 py-1 text-[13px]">
                <span className="min-w-0 truncate">{alpha.name}</span>
                {isDrawn ? (
                  <span className="shrink-0 text-xs text-muted-foreground">drawing</span>
                ) : (
                  drawn.length < MAX_DRAWN && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-6 shrink-0 px-2"
                      onClick={() => onDrawWith(alpha.alpha_id)}
                    >
                      Draw together
                    </Button>
                  )
                )}
              </li>
            );
          })}
        </ul>
        {detail.alphas_total > NODE_ALPHA_PAGE_SIZE && (
          <div className="flex items-center justify-between gap-2 pt-1 text-xs text-muted-foreground">
            <span>
              {alphaOffset + 1}–{alphaOffset + detail.alphas.length} of {detail.alphas_total}
            </span>
            <span className="flex gap-1">
              <Button
                variant="outline"
                size="sm"
                aria-label="Previous alphas"
                className="h-6 w-6 px-0"
                disabled={alphaOffset === 0}
                onClick={() => onAlphaOffset(Math.max(0, alphaOffset - NODE_ALPHA_PAGE_SIZE))}
              >
                ‹
              </Button>
              <Button
                variant="outline"
                size="sm"
                aria-label="Next alphas"
                className="h-6 w-6 px-0"
                disabled={alphaOffset + detail.alphas.length >= detail.alphas_total}
                onClick={() => onAlphaOffset(alphaOffset + NODE_ALPHA_PAGE_SIZE)}
              >
                ›
              </Button>
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

function AlphaBody({ alpha }: { alpha: AlphaItem }) {
  return (
    <div className="space-y-3">
      <div>
        <p className="break-words text-sm font-semibold">{alpha.name}</p>
        <p className="mt-1">
          <StatePill state={alphaStateOf(alpha.status)} />
        </p>
      </div>
      <dl>
        <Row label="Id" value={alpha.alpha_id} />
        <Row label="Nodes" value={alpha.node_count} />
      </dl>
      {alpha.note && <p className="break-words text-[13px]">{alpha.note}</p>}
      <p className="text-xs text-muted-foreground">Click a node on the graph to see its details and sharing alphas.</p>
    </div>
  );
}

export function NodePanel({
  detail,
  loading,
  error,
  alpha,
  hasSelection,
  drawn,
  onDrawWith,
  alphaOffset,
  onAlphaOffset,
}: {
  detail: NodeDetail | undefined;
  loading: boolean;
  error: unknown;
  alpha: AlphaItem | undefined;
  hasSelection: boolean;
  drawn: number[];
  onDrawWith: (alphaId: number) => void;
  alphaOffset: number;
  onAlphaOffset: (offset: number) => void;
}) {
  return (
    <section aria-label="Details" className="min-h-0 overflow-y-auto border-t p-3 lg:border-l lg:border-t-0">
      {hasSelection ? (
        <>
          {loading && <Skeleton className="h-24" />}
          {error ? <ErrorAlert message={`Could not load the node: ${errorText(error)}`} /> : null}
          {detail && (
            <NodeBody
              detail={detail}
              drawn={drawn}
              onDrawWith={onDrawWith}
              alphaOffset={alphaOffset}
              onAlphaOffset={onAlphaOffset}
            />
          )}
        </>
      ) : alpha ? (
        <AlphaBody alpha={alpha} />
      ) : (
        <p className="text-[13px] text-muted-foreground">Click a node on the graph to see its details.</p>
      )}
    </section>
  );
}
