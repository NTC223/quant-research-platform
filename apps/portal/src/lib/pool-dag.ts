import { keepPreviousData, useQuery } from '@tanstack/react-query';

const BASE = `${process.env.NEXT_PUBLIC_API_URL ?? ''}/api/v1/pool-dag`;

const REFRESH_MS = 30_000;

export type NodeState = 'computed' | 'waiting' | 'failed' | 'not_run' | 'pending';
export type AlphaStatus = 'failed' | 'waiting' | 'pending' | 'done';

export interface NightItem {
  session_d: string;
  state: string;
}

export interface StoppedBatch {
  run_no: number;
  batch_no: number | null;
  failed_node_id: string | null;
  failed_node_label: string | null;
  not_run_count: number;
  error: string | null;
}

export interface NightSummary {
  session_d: string;
  state: string;
  held: boolean;
  held_reason: string | null;
  partial_runs: number;
  current_run_no: number | null;
  batches_done: number;
  batches_total: number;
  node_counts: Record<NodeState, number>;
  waiting_families: Record<string, string | null>;
  alpha_counts: Record<AlphaStatus, number>;
  stopped_batches: StoppedBatch[];
  merged_nodes: number;
  unmerged_nodes: number;
  saving_ratio: number;
  updated_at: string | null;
}

export interface AlphaItem {
  alpha_id: number;
  name: string;
  status: AlphaStatus;
  node_count: number;
  note: string;
}

export interface AlphaPage {
  items: AlphaItem[];
  total: number;
}

export interface GraphNode {
  id: string;
  label: string;
  kind: 'field' | 'operator' | 'output';
  state: NodeState;
  shared_count: number;
  output_of: number | null;
}

export interface Graph {
  nodes: GraphNode[];
  edges: [string, string][] | string[][];
}

export interface WaitingOn {
  families?: Record<string, string | null>;
  fields?: string[];
}

export interface NodeDetail {
  id: string;
  label: string;
  kind: GraphNode['kind'];
  state: NodeState;
  waiting_on: WaitingOn;
  error: string | null;
  run_no: number | null;
  batch_no: number | null;
  stopped_by: StoppedBatch | null;
  parent_ids: string[];
  child_ids: string[];
  shared_count: number;
  alphas: AlphaItem[];
  alphas_total: number;
}

export const NODE_ALPHA_PAGE_SIZE = 50;

export class PoolDagError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { redirect: 'manual' });
  if (res.type === 'opaqueredirect') throw new PoolDagError(401, 'session expired');
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new PoolDagError(res.status, typeof body?.detail === 'string' ? body.detail : `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export function isLiveNight(state: string | undefined): boolean {
  return state === 'open' || state === 'finalizing';
}

function refetchEvery(live: boolean): number | false {
  return live ? REFRESH_MS : false;
}

export function useNights() {
  return useQuery({ queryKey: ['pool-dag', 'nights'], queryFn: () => get<NightItem[]>('/nights') });
}

export function useNightSummary(d: string | null) {
  return useQuery({
    queryKey: ['pool-dag', d, 'summary'],
    queryFn: () => get<NightSummary>(`/nights/${d}`),
    enabled: d !== null,
    refetchInterval: (query) => refetchEvery(isLiveNight(query.state.data?.state)),
  });
}

export function useAlphas(d: string | null, opts: { q?: string; offset?: number; limit?: number }, live: boolean) {
  const params = new URLSearchParams({ offset: String(opts.offset ?? 0), limit: String(opts.limit ?? 500) });
  if (opts.q) params.set('q', opts.q);
  return useQuery({
    queryKey: ['pool-dag', d, 'alphas', params.toString()],
    queryFn: () => get<AlphaPage>(`/nights/${d}/alphas?${params}`),
    enabled: d !== null,
    placeholderData: keepPreviousData,
    refetchInterval: refetchEvery(live),
  });
}

export function useGraph(d: string | null, alphaIds: number[], live: boolean) {
  return useQuery({
    queryKey: ['pool-dag', d, 'graph', alphaIds],
    queryFn: () => get<Graph>(`/nights/${d}/graph?alpha_ids=${alphaIds.join(',')}`),
    enabled: d !== null && alphaIds.length > 0,
    placeholderData: keepPreviousData,
    refetchInterval: refetchEvery(live),
  });
}

export function useFullGraph(d: string | null, enabled: boolean, live: boolean) {
  return useQuery({
    queryKey: ['pool-dag', d, 'full-graph'],
    queryFn: () => get<Graph>(`/nights/${d}/full-graph`),
    enabled: d !== null && enabled,
    refetchInterval: enabled ? refetchEvery(live) : false,
  });
}

export function useNodeDetail(d: string | null, nodeId: string | null, live: boolean, alphaOffset = 0) {
  return useQuery({
    queryKey: ['pool-dag', d, 'node', nodeId, alphaOffset],
    queryFn: () =>
      get<NodeDetail>(
        `/nights/${d}/nodes/${encodeURIComponent(nodeId as string)}?offset=${alphaOffset}&limit=${NODE_ALPHA_PAGE_SIZE}`
      ),
    enabled: d !== null && nodeId !== null,
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[3] === nodeId ? previous : undefined),
    refetchInterval: refetchEvery(live),
  });
}
