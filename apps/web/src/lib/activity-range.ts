import { VN_TZ } from './vn-time';

export type ActivityBucket = 'day' | 'week' | 'week4' | 'month' | 'year';
export type ActivityMode = 'week' | 'month' | 'year' | 'custom';

const DAY = 86_400_000;

function parse(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

function fmt(d: Date): string {
  return d.toISOString().slice(0, 10);
}

export function addDays(iso: string, n: number): string {
  return fmt(new Date(parse(iso).getTime() + n * DAY));
}

export function addMonths(iso: string, n: number): string {
  const d = parse(iso);
  const total = d.getUTCFullYear() * 12 + d.getUTCMonth() + n;
  const y = Math.floor(total / 12);
  const m = total % 12;
  const last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
  return fmt(new Date(Date.UTC(y, m, Math.min(d.getUTCDate(), last))));
}

export function todayVn(): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: VN_TZ }).format(new Date());
}

export function diffDays(a: string, b: string): number {
  return Math.round((parse(b).getTime() - parse(a).getTime()) / DAY);
}

export function mondayOf(iso: string): string {
  const dow = (parse(iso).getUTCDay() + 6) % 7;
  return addDays(iso, -dow);
}

export interface ActivityRange {
  from: string;
  to: string;
  bucket: ActivityBucket;
}

export function pickBucket(from: string, to: string): ActivityBucket {
  const oneYearEnd = addDays(addMonths(from, 12), -1);
  if (to > oneYearEnd) return 'year';
  const twoMonthsEnd = addDays(addMonths(from, 2), -1);
  if (to >= twoMonthsEnd) return 'month';
  return diffDays(from, to) + 1 <= 31 ? 'day' : 'week';
}

export function rangeFor(mode: Exclude<ActivityMode, 'custom'>, anchor: string): ActivityRange {
  if (mode === 'week') {
    const from = mondayOf(anchor);
    return { from, to: addDays(from, 6), bucket: 'day' };
  }
  if (mode === 'month') {
    const from = `${anchor.slice(0, 7)}-01`;
    return { from, to: addDays(addMonths(from, 1), -1), bucket: 'week4' };
  }
  const y = anchor.slice(0, 4);
  return { from: `${y}-01-01`, to: `${y}-12-31`, bucket: 'month' };
}

export function customRange(from: string, to: string): ActivityRange {
  return { from, to, bucket: pickBucket(from, to) };
}

export function shiftAnchor(mode: Exclude<ActivityMode, 'custom'>, anchor: string, dir: -1 | 1): string {
  if (mode === 'week') return addDays(anchor, 7 * dir);
  if (mode === 'month') return addMonths(`${anchor.slice(0, 7)}-01`, dir);
  return addMonths(`${anchor.slice(0, 4)}-01-01`, 12 * dir);
}

const d2 = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;

export function bucketLabel(bucket: ActivityBucket, start: string, end: string): string {
  if (bucket === 'day') return d2(start);
  if (bucket === 'month') return `${start.slice(5, 7)}/${start.slice(0, 4)}`;
  if (bucket === 'year') return start.slice(0, 4);
  return start === end ? d2(start) : `${d2(start)}–${d2(end)}`;
}

export function rangeTitle(mode: ActivityMode, r: ActivityRange): string {
  if (mode === 'week') return `${d2(r.from)} – ${d2(r.to)}/${r.to.slice(0, 4)}`;
  if (mode === 'month') return `${r.from.slice(5, 7)}/${r.from.slice(0, 4)}`;
  if (mode === 'year') return r.from.slice(0, 4);
  return `${d2(r.from)}/${r.from.slice(0, 4)} – ${d2(r.to)}/${r.to.slice(0, 4)}`;
}
