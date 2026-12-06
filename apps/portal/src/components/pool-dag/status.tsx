import type { AlphaStatus, NodeState } from '@/lib/pool-dag';

export const STATE_COLOR: Record<NodeState, string> = {
  computed: '#2f9e5f',
  waiting: '#d39b1c',
  failed: '#d0392b',
  not_run: '#b8c0c5',
  pending: '#b8c0c5',
};

const PILL: Record<NodeState, { bg: string; fg: string }> = {
  computed: { bg: '#e1f3ea', fg: '#1d6b40' },
  waiting: { bg: '#fff1d6', fg: '#7a5300' },
  failed: { bg: '#fde7e5', fg: '#a3261c' },
  not_run: { bg: '#eef0f1', fg: '#68737d' },
  pending: { bg: '#eef0f1', fg: '#68737d' },
};

export const STATE_LABEL: Record<NodeState, string> = {
  computed: 'computed',
  waiting: 'waiting for data',
  failed: 'failed',
  not_run: 'not run',
  pending: 'pending',
};

export const ALPHA_GROUPS: { status: AlphaStatus; label: string }[] = [
  { status: 'failed', label: 'Failed' },
  { status: 'waiting', label: 'Waiting for data' },
  { status: 'pending', label: 'Pending' },
  { status: 'done', label: 'Done' },
];

const ALPHA_STATE: Record<AlphaStatus, NodeState> = {
  failed: 'failed',
  waiting: 'waiting',
  pending: 'pending',
  done: 'computed',
};

export function alphaStateOf(status: AlphaStatus): NodeState {
  return ALPHA_STATE[status];
}

export function stateLabel(state: NodeState, kind?: string): string {
  return kind === 'field' && state === 'computed' ? 'ready' : STATE_LABEL[state];
}

export function StatePill({ state, kind }: { state: NodeState; kind?: string }) {
  const { bg, fg } = PILL[state];
  return (
    <span className="inline-block rounded-[10px] px-2 py-0.5 text-xs font-medium" style={{ background: bg, color: fg }}>
      {stateLabel(state, kind)}
    </span>
  );
}

export function StateDot({ state }: { state: NodeState }) {
  return (
    <span
      aria-hidden="true"
      className="inline-block h-2 w-2 shrink-0 rounded-full"
      style={{ background: STATE_COLOR[state] }}
    />
  );
}
