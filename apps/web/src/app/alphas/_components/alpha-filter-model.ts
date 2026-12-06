export type FilterKind = 'number' | 'text' | 'date' | 'enum' | 'tag';
export type FilterOp =
  | 'gt' | 'gte' | 'lt' | 'lte' | 'eq' | 'neq' | 'between' | 'contains' | 'startswith' | 'in';

export interface FilterCond {
  field: string;
  op: FilterOp;
  value: number | string | Array<number | string>;
}

export interface FieldDef {
  key: string;
  label: string;
  kind: FilterKind;
  scale?: number;
  optionsKey?: string;
  hint?: string;
}

export const FIELD_DEFS: FieldDef[] = [
  { key: 'id', label: 'ID', kind: 'text' },
  { key: 'name', label: 'Name', kind: 'text' },
  { key: 'status', label: 'Status', kind: 'enum', optionsKey: 'status' },
  { key: 'type', label: 'Type', kind: 'enum', optionsKey: 'type' },
  { key: 'language', label: 'Language', kind: 'enum', optionsKey: 'language' },
  { key: 'date_created', label: 'Date Created (EST)', kind: 'date', hint: 'YYYY-MM-DD' },
  { key: 'date_submitted', label: 'Date Submitted (EST)', kind: 'date', hint: 'YYYY-MM-DD' },
  { key: 'region', label: 'Region', kind: 'enum', optionsKey: 'region' },
  { key: 'universe', label: 'Universe', kind: 'enum', optionsKey: 'universe' },
  { key: 'delay', label: 'Delay', kind: 'number' },
  { key: 'decay', label: 'Decay', kind: 'number' },
  { key: 'neutralization', label: 'Neutralization', kind: 'enum', optionsKey: 'neutralization' },
  { key: 'truncation', label: 'Truncation', kind: 'number' },
  { key: 'pasteurization', label: 'Pasteurization', kind: 'enum', optionsKey: 'pasteurization' },
  { key: 'sharpe', label: 'Sharpe', kind: 'number' },
  { key: 'returns', label: 'Returns (%)', kind: 'number', scale: 0.01 },
  { key: 'turnover', label: 'Turnover (%)', kind: 'number', scale: 0.01 },
  { key: 'drawdown', label: 'Drawdown (%)', kind: 'number', scale: 0.01 },
  { key: 'margin', label: 'Margin (bps)', kind: 'number', scale: 0.0001 },
  { key: 'fitness', label: 'Fitness', kind: 'number' },
  { key: 'book_size', label: 'Book Size', kind: 'number' },
];

export const fieldDef = (key: string): FieldDef | undefined => FIELD_DEFS.find((f) => f.key === key);

export const OP_LABELS: Record<FilterOp, string> = {
  gt: 'greater than',
  gte: 'greater than or equal',
  lt: 'less than',
  lte: 'less than or equal',
  eq: 'equals',
  neq: 'does not equal',
  between: 'between',
  contains: 'contains',
  startswith: 'starts with',
  in: 'is any of',
};

export function opsFor(kind: FilterKind): FilterOp[] {
  switch (kind) {
    case 'number':
    case 'date':
      return ['gt', 'gte', 'lt', 'lte', 'eq', 'neq', 'between'];
    case 'text':
      return ['contains', 'eq', 'neq', 'startswith'];
    case 'enum':
      return ['in', 'eq', 'neq'];
    case 'tag':
      return ['in', 'contains'];
  }
}

const SYMBOL_OPS: Array<[string, FilterOp]> = [
  ['>=', 'gte'], ['<=', 'lte'], ['!=', 'neq'], ['<>', 'neq'], ['==', 'eq'],
  ['>', 'gt'], ['<', 'lt'], ['=', 'eq'],
];

const NUMBER_RE = /^-?\d+(\.\d+)?$/;
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export function parseQuickFilter(field: string, raw: string): FilterCond | null {
  const def = fieldDef(field);
  const text = raw.trim();
  if (!def || !text) return null;

  if (def.kind === 'text') {
    return { field, op: 'contains', value: text };
  }

  const valid = (s: string) => (def.kind === 'date' ? DATE_RE.test(s) : NUMBER_RE.test(s));
  const conv = (s: string) => (def.kind === 'date' ? s : Number(s));

  const range = text.split(/\s*(?:\.\.|\bto\b)\s*/i);
  if (range.length === 2 && valid(range[0].trim()) && valid(range[1].trim())) {
    return { field, op: 'between', value: [conv(range[0].trim()), conv(range[1].trim())] };
  }
  for (const [sym, op] of SYMBOL_OPS) {
    if (text.startsWith(sym)) {
      const rest = text.slice(sym.length).trim();
      return valid(rest) ? { field, op, value: conv(rest) } : null;
    }
  }
  return valid(text) ? { field, op: 'eq', value: conv(text) } : null;
}

export function describeCond(c: FilterCond): string {
  const label = fieldDef(c.field)?.label ?? c.field;
  const val = Array.isArray(c.value) ? c.value.join(c.op === 'between' ? ' – ' : ', ') : String(c.value);
  return `${label} ${OP_LABELS[c.op]} ${val}`;
}

export function serializeFilters(conds: FilterCond[]): string | undefined {
  if (conds.length === 0) return undefined;
  const body = conds.map((c) => {
    const scale = fieldDef(c.field)?.scale;
    const conv = (v: number | string) =>
      scale !== undefined && typeof v === 'number' ? Number((v * scale).toPrecision(12)) : v;
    const value = Array.isArray(c.value) ? c.value.map(conv) : conv(c.value);
    return { field: c.field, op: c.op, value };
  });
  return JSON.stringify(body);
}
