'use client';

import { X } from 'lucide-react';
import { useDeferredValue, useEffect, useMemo, useState } from 'react';

import { EmptyState } from '@/components/empty-state';
import { ErrorAlert, errorText } from '@/components/iam/common';
import { AlphaList } from '@/components/pool-dag/alpha-list';
import { DagCanvas } from '@/components/pool-dag/dag-canvas';
import { NightHeader } from '@/components/pool-dag/night-header';
import { NodePanel } from '@/components/pool-dag/node-panel';
import { StatTiles, StoppedBatchErrors } from '@/components/pool-dag/stat-tiles';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  isLiveNight,
  PoolDagError,
  useAlphas,
  useFullGraph,
  useGraph,
  useNightSummary,
  useNights,
  useNodeDetail,
} from '@/lib/pool-dag';

const FULL_GRAPH_MAX_NODES = 150;

export default function PoolDagPage() {
  const nights = useNights();
  const [pickedNight, setPickedNight] = useState<string | null>(null);
  const night = pickedNight ?? nights.data?.[0]?.session_d ?? null;

  const summary = useNightSummary(night);
  const live = isLiveNight(summary.data?.state);

  const [query, setQuery] = useState('');
  const deferredQuery = useDeferredValue(query.trim());
  const alphas = useAlphas(night, { q: deferredQuery || undefined }, live);

  const [drawn, setDrawn] = useState<number[]>([]);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [showFull, setShowFull] = useState(false);

  const firstAlpha = alphas.isPlaceholderData ? undefined : alphas.data?.items[0]?.alpha_id;
  useEffect(() => {
    if (drawn.length === 0 && firstAlpha !== undefined && !deferredQuery) setDrawn([firstAlpha]);
  }, [drawn.length, firstAlpha, deferredQuery]);

  const alphaGraph = useGraph(night, drawn, live);
  const fullGraph = useFullGraph(night, showFull, live);
  const activeGraph = showFull ? fullGraph : alphaGraph;
  const graph = activeGraph.data;

  useEffect(() => {
    if (selectedNode && graph && !activeGraph.isPlaceholderData && !graph.nodes.some((n) => n.id === selectedNode)) {
      setSelectedNode(null);
    }
  }, [graph, selectedNode, activeGraph.isPlaceholderData]);

  const alphaPageKey = `${night}/${selectedNode}`;
  const [alphaPage, setAlphaPage] = useState({ key: alphaPageKey, offset: 0 });
  const alphaOffset = alphaPage.key === alphaPageKey ? alphaPage.offset : 0;

  const detail = useNodeDetail(night, selectedNode, live, alphaOffset);

  const alphaName = useMemo(() => {
    const names = new Map<number, string>();
    for (const alpha of alphas.data?.items ?? []) names.set(alpha.alpha_id, alpha.name);
    for (const alpha of detail.data?.alphas ?? []) names.set(alpha.alpha_id, alpha.name);
    return names;
  }, [alphas.data, detail.data]);

  const changeNight = (d: string) => {
    setPickedNight(d);
    setDrawn([]);
    setSelectedNode(null);
    setShowFull(false);
  };

  const pickAlpha = (alphaId: number) => {
    setDrawn([alphaId]);
    setSelectedNode(null);
    setShowFull(false);
  };

  if (nights.isLoading) {
    return <Skeleton className="h-96" />;
  }
  if ([nights.error, summary.error].some((e) => e instanceof PoolDagError && e.status === 401)) {
    return (
      <EmptyState
        title="Session expired"
        action={
          <a href="/oauth2/start" className="text-primary underline">
            Log in again
          </a>
        }
      />
    );
  }
  if (nights.error) {
    return <ErrorAlert message={`Could not load the list of nights: ${errorText(nights.error)}`} />;
  }
  if (!nights.data?.length) {
    return <EmptyState title="No nights with data yet" description="This page has data after the pool runs its first night." />;
  }

  const canShowFull = summary.data !== undefined && summary.data.merged_nodes <= FULL_GRAPH_MAX_NODES;
  const currentAlpha = alphas.data?.items.find((a) => a.alpha_id === drawn[drawn.length - 1]);

  return (
    <div className="space-y-4">
      <NightHeader nights={nights.data} value={night} onChange={changeNight} summary={summary.data} />
      {summary.error ? <ErrorAlert message={`Could not load this night: ${errorText(summary.error)}`} /> : null}
      {summary.data ? <StatTiles summary={summary.data} /> : <Skeleton className="h-20" />}
      {summary.data ? <StoppedBatchErrors batches={summary.data.stopped_batches} /> : null}

      <div className="overflow-hidden rounded border bg-card">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5">
          <h2 className="text-sm font-semibold">DAG theo alpha</h2>
          <Button
            variant="outline"
            size="sm"
            className="h-7"
            disabled={!canShowFull}
            title={canShowFull ? undefined : `The full graph is drawn only when the merged DAG has at most ${FULL_GRAPH_MAX_NODES} nodes`}
            aria-pressed={showFull}
            onClick={() => {
              setShowFull(!showFull);
              setSelectedNode(null);
            }}
          >
            View all
          </Button>
        </div>
        <div className="grid lg:h-[560px] lg:grid-cols-[236px_minmax(0,1fr)_280px]">
          <AlphaList
            items={alphas.data?.items ?? []}
            total={alphas.data?.total ?? 0}
            query={query}
            onQuery={setQuery}
            drawn={showFull ? [] : drawn}
            onPick={pickAlpha}
          />
          <div className="flex min-h-[420px] min-w-0 flex-col lg:min-h-0">
            <section aria-label="Drawing" className="flex min-h-10 flex-wrap items-center gap-1.5 border-b px-3 py-1.5 text-xs">
              <span className="text-muted-foreground">Drawing:</span>
              {showFull ? (
                <span className="font-medium">the full merged DAG for this night</span>
              ) : (
                drawn.map((alphaId) => {
                  const name = alphaName.get(alphaId) ?? `#${alphaId}`;
                  return (
                    <span key={alphaId} className="inline-flex items-center gap-1 rounded-[10px] bg-muted px-2 py-0.5 font-medium">
                      {name}
                      {drawn.length > 1 && (
                        <button
                          type="button"
                          aria-label={`Remove ${name}`}
                          className="text-muted-foreground hover:text-foreground"
                          onClick={() => setDrawn(drawn.filter((a) => a !== alphaId))}
                        >
                          <X className="h-3 w-3" aria-hidden="true" />
                        </button>
                      )}
                    </span>
                  );
                })
              )}
            </section>
            <div className="relative min-h-0 flex-1">
              {activeGraph.error && graph ? (
                <div className="absolute inset-x-3 top-3 z-10">
                  <ErrorAlert message={`Could not refresh the graph: ${errorText(activeGraph.error)}`} />
                </div>
              ) : null}
              {activeGraph.error && !graph ? (
                <div className="p-3">
                  <ErrorAlert message={`Could not load the graph: ${errorText(activeGraph.error)}`} />
                </div>
              ) : graph ? (
                <DagCanvas
                  graph={graph}
                  selectedId={selectedNode}
                  onSelect={setSelectedNode}
                  highlightShared={!showFull && drawn.length > 1}
                />
              ) : (
                <Skeleton className="m-3 h-40" />
              )}
            </div>
          </div>
          <NodePanel
            detail={detail.data}
            loading={detail.isLoading}
            error={detail.error}
            alpha={showFull ? undefined : currentAlpha}
            hasSelection={selectedNode !== null}
            drawn={drawn}
            alphaOffset={alphaOffset}
            onAlphaOffset={(offset) => setAlphaPage({ key: alphaPageKey, offset })}
            onDrawWith={(alphaId) => {
              setShowFull(false);
              setDrawn((current) => (current.includes(alphaId) || current.length >= 4 ? current : [...current, alphaId]));
            }}
          />
        </div>
      </div>
    </div>
  );
}
