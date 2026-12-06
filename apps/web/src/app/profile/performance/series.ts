export interface DayPoint {
  date: string;
  count: number;
}

const DAY_MS = 86_400_000;
const toUtcMs = (iso: string) => Date.parse(`${iso}T00:00:00Z`);

export function fillDays(byDay: readonly DayPoint[], from: string, to: string): DayPoint[] {
  const counts = new Map(byDay.map((d) => [d.date, d.count]));
  const out: DayPoint[] = [];
  for (let t = toUtcMs(from); t <= toUtcMs(to); t += DAY_MS) {
    const date = new Date(t).toISOString().slice(0, 10);
    out.push({ date, count: counts.get(date) ?? 0 });
  }
  return out;
}

export function sumRange(days: readonly DayPoint[], startIdx: number, endIdx: number): number {
  const lo = Math.max(0, startIdx);
  const hi = Math.min(days.length - 1, endIdx);
  let total = 0;
  for (let i = lo; i <= hi; i += 1) total += days[i].count;
  return total;
}

export function formatDay(iso: string): string {
  return `${iso.slice(5, 7)}/${iso.slice(8, 10)}/${iso.slice(0, 4)}`;
}

const LONG_DAY = new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC' });

export function formatLongDay(iso: string): string {
  return LONG_DAY.format(new Date(`${iso}T00:00:00Z`));
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function formatTickLabel(iso: string, yearBoundary: boolean): string {
  if (yearBoundary) return iso.slice(0, 4);
  return `${Number(iso.slice(8, 10))}. ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;
}

const pad2 = (n: number) => String(n).padStart(2, '0');

export function toIsoDay(time: unknown): string | null {
  if (typeof time === 'string') return time;
  if (typeof time === 'number') return new Date(time * 1000).toISOString().slice(0, 10);
  if (time && typeof time === 'object' && 'year' in time && 'month' in time && 'day' in time) {
    const t = time as { year: number; month: number; day: number };
    return `${t.year}-${pad2(t.month)}-${pad2(t.day)}`;
  }
  return null;
}
