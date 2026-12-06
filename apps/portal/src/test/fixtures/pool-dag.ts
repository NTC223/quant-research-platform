import { http, HttpResponse } from 'msw';

export const POOL_BASE = '*/api/v1/pool-dag';
export const NIGHT = '2026-10-29';

export const nights = [
  { session_d: NIGHT, state: 'open' },
  { session_d: '2026-10-28', state: 'closed' },
];

export const summary = {
  session_d: NIGHT,
  state: 'open',
  held: false,
  held_reason: null,
  partial_runs: 2,
  current_run_no: 2,
  batches_done: 3,
  batches_total: 5,
  node_counts: { computed: 40, waiting: 6, failed: 1, not_run: 4, pending: 2 },
  waiting_families: { fundamental: '2026-10-28' },
  alpha_counts: { failed: 1, waiting: 2, pending: 0, done: 1 },
  stopped_batches: [
    {
      run_no: 2,
      batch_no: 3,
      failed_node_id: 'n_rank',
      failed_node_label: 'rank(x)',
      not_run_count: 4,
      error: 'ZeroDivisionError: chia 0',
    },
  ],
  merged_nodes: 53,
  unmerged_nodes: 106,
  saving_ratio: 0.5,
  updated_at: '2026-10-30T02:15:00Z',
};

export const alphaFailed = { alpha_id: 11, name: 'alpha-loi', status: 'failed', node_count: 3, note: 'failed at rank(x)' };
export const alphaWaitA = { alpha_id: 12, name: 'alpha-cho-a', status: 'waiting', node_count: 3, note: 'waiting for fundamental' };
export const alphaWaitB = { alpha_id: 13, name: 'alpha-cho-b', status: 'waiting', node_count: 2, note: 'waiting for fundamental' };
export const alphaDone = { alpha_id: 14, name: 'alpha-xong', status: 'done', node_count: 2, note: '' };
export const alphaExtra = { alpha_id: 15, name: 'alpha-them', status: 'done', node_count: 2, note: '' };
export const alphaPage = { items: [alphaFailed, alphaWaitA, alphaWaitB, alphaDone], total: 4 };

const close = { id: 'n_close', label: 'close', kind: 'field', state: 'computed', shared_count: 4, output_of: null };
const mean = { id: 'n_mean', label: 'ts_mean(close, 5)', kind: 'operator', state: 'computed', shared_count: 2, output_of: null };

function outputNode(alphaId: number, id: string, state: string) {
  return { id, label: `output #${alphaId}`, kind: 'output', state, shared_count: 1, output_of: alphaId };
}

const GRAPHS: Record<number, { nodes: object[]; edges: string[][] }> = {
  11: {
    nodes: [close, mean, outputNode(11, 'n_rank', 'failed')],
    edges: [['n_close', 'n_mean'], ['n_mean', 'n_rank']],
  },
  12: {
    nodes: [close, mean, outputNode(12, 'n_wait', 'waiting')],
    edges: [['n_close', 'n_mean'], ['n_mean', 'n_wait']],
  },
  13: {
    nodes: [close, outputNode(13, 'n_notrun', 'not_run')],
    edges: [['n_close', 'n_notrun']],
  },
  14: {
    nodes: [close, outputNode(14, 'n_pending', 'pending')],
    edges: [['n_close', 'n_pending']],
  },
  15: {
    nodes: [close, outputNode(15, 'n_extra', 'computed')],
    edges: [['n_close', 'n_extra']],
  },
};

export function graphFor(ids: number[]) {
  const nodes = new Map<string, object & { id: string }>();
  const edges = new Map<string, string[]>();
  for (const id of ids) {
    for (const node of GRAPHS[id].nodes as (object & { id: string })[]) nodes.set(node.id, node);
    for (const edge of GRAPHS[id].edges) edges.set(edge.join('>'), edge);
  }
  return { nodes: [...nodes.values()], edges: [...edges.values()] };
}

const baseDetail = {
  waiting_on: {},
  error: null,
  run_no: 2,
  batch_no: 3,
  stopped_by: null,
  parent_ids: [],
  child_ids: [],
  shared_count: 1,
  alphas: [],
  alphas_total: 0,
};

export const nodeDetails: Record<string, object> = {
  n_close: {
    ...baseDetail,
    id: 'n_close',
    label: 'close',
    kind: 'field',
    state: 'computed',
    shared_count: 5,
    alphas: [alphaFailed, alphaWaitA, alphaWaitB, alphaDone, alphaExtra],
    alphas_total: 5,
  },
  n_mean: {
    ...baseDetail,
    id: 'n_mean',
    label: 'ts_mean(close, 5)',
    kind: 'operator',
    state: 'computed',
    parent_ids: ['n_close'],
    child_ids: ['n_rank', 'n_wait'],
    shared_count: 2,
    alphas: [alphaFailed, alphaWaitA],
    alphas_total: 2,
  },
  n_rank: {
    ...baseDetail,
    id: 'n_rank',
    label: 'output #11',
    kind: 'output',
    state: 'failed',
    error: 'ZeroDivisionError: chia 0',
    parent_ids: ['n_mean'],
    alphas: [alphaFailed],
    alphas_total: 1,
  },
  n_wait: {
    ...baseDetail,
    id: 'n_wait',
    label: 'output #12',
    kind: 'output',
    state: 'waiting',
    batch_no: null,
    waiting_on: { families: { fundamental: '2026-10-28' }, fields: ['net_income'] },
    alphas: [alphaWaitA],
    alphas_total: 1,
  },
  n_notrun: {
    ...baseDetail,
    id: 'n_notrun',
    label: 'output #13',
    kind: 'output',
    state: 'not_run',
    stopped_by: summary.stopped_batches[0],
    alphas: [alphaWaitB],
    alphas_total: 1,
  },
  n_pending: {
    ...baseDetail,
    id: 'n_pending',
    label: 'output #14',
    kind: 'output',
    state: 'pending',
    run_no: null,
    batch_no: null,
    alphas: [alphaDone],
    alphas_total: 1,
  },
  n_extra: {
    ...baseDetail,
    id: 'n_extra',
    label: 'output #15',
    kind: 'output',
    state: 'computed',
    alphas: [alphaExtra],
    alphas_total: 1,
  },
};

export interface PoolDagCalls {
  summary: number;
}

export function poolDagHandlers(
  overrides: { summary?: object; nights?: object[]; alphas?: object; calls?: PoolDagCalls } = {}
) {
  const summaryBody = overrides.summary ?? summary;
  return [
    http.get(`${POOL_BASE}/nights`, () => HttpResponse.json(overrides.nights ?? nights)),
    http.get(`${POOL_BASE}/nights/:d`, () => {
      if (overrides.calls) overrides.calls.summary += 1;
      return HttpResponse.json(summaryBody);
    }),
    http.get(`${POOL_BASE}/nights/:d/alphas`, ({ request }) => {
      const q = new URL(request.url).searchParams.get('q')?.toLowerCase();
      const page = (overrides.alphas ?? alphaPage) as typeof alphaPage;
      if (!q) return HttpResponse.json(page);
      const items = page.items.filter((i) => i.name.includes(q));
      return HttpResponse.json({ items, total: items.length });
    }),
    http.get(`${POOL_BASE}/nights/:d/graph`, ({ request }) => {
      const ids = new URL(request.url).searchParams.get('alpha_ids')!.split(',').map(Number);
      return HttpResponse.json(graphFor(ids));
    }),
    http.get(`${POOL_BASE}/nights/:d/full-graph`, () => HttpResponse.json(graphFor([11, 12, 13, 14]))),
    http.get(`${POOL_BASE}/nights/:d/nodes/:id`, ({ params }) =>
      HttpResponse.json(nodeDetails[params.id as string])
    ),
  ];
}
