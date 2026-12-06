'use client';

import Link from 'next/link';
import React, { useEffect, useMemo, useRef, useState } from 'react';

import { ErrorState } from '@/components/data/error-state';
import { Skeleton } from '@/components/ui/skeleton';
import {
  useOverviewActivity,
  useOverviewStats,
  type OverviewStatsDays,
} from '@/lib/api/queries/admins';
import {
  bucketLabel,
  customRange,
  rangeFor,
  rangeTitle,
  shiftAnchor,
  todayVn,
  type ActivityMode,
} from '@/lib/activity-range';
import type { components } from '@/lib/api/schema';
import {
  COLOR_COMMENTS,
  COLOR_GRID,
  COLOR_MUTED,
  COLOR_POSTS,
  COLOR_SURFACE,
  REASON_COLORS,
} from './dashboard-colors';

type Stats = components['schemas']['OverviewStatsResponse'];
type Activity = components['schemas']['ActivityResponse'];

const PERIODS: { value: OverviewStatsDays; label: string; title: string }[] = [
  { value: 1, label: 'Today', title: 'today' },
  { value: 7, label: 'Last 7 days', title: 'last 7 days' },
  { value: 30, label: 'Last 30 days', title: 'last 30 days' },
];

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(Math.floor(el.getBoundingClientRect().width));
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      const w = Math.floor(entries[0]?.contentRect.width ?? 0);
      if (w > 0) setWidth(w);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return { ref, width };
}

function deltaPct(cur: number, prev: number): number | null {
  if (prev === 0) return null;
  return Math.round(((cur - prev) / prev) * 100);
}

const COLOR_UP = '#1a7f37';
const COLOR_DOWN = '#cc3340';

function TrendArrow({ up }: { up: boolean }) {
  const color = up ? COLOR_UP : COLOR_DOWN;
  return (
    <svg width={20} height={14} viewBox="0 0 20 14" aria-hidden="true" className="shrink-0">
      <path
        d={up ? 'M1 12 L7 6 L11 9 L17 2' : 'M1 2 L7 8 L11 5 L17 12'}
        fill="none"
        stroke={color}
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d={up ? 'M12 1.5 L18 1.5 L18 7.5' : 'M12 12.5 L18 12.5 L18 6.5'} fill="none" stroke={color} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function Delta({ cur, prev }: { cur: number; prev: number }) {
  const diff = cur - prev;
  if (diff === 0) return <span className="text-xs text-[#68737d]">No change</span>;
  const up = diff > 0;
  const pct = deltaPct(cur, prev);
  return (
    <span
      className="inline-flex items-center gap-1 text-xs font-semibold tabular-nums"
      style={{ color: up ? COLOR_UP : COLOR_DOWN }}
      data-trend={up ? 'up' : 'down'}
    >
      <TrendArrow up={up} />
      {up ? '+' : '−'}
      {Math.abs(diff)}
      {pct === null ? '' : ` (${up ? '+' : '−'}${Math.abs(pct)}%)`}
    </span>
  );
}

function KpiCard({ label, value, extra }: { label: string; value: number; extra: React.ReactNode }) {
  return (
    <div className="rounded border border-[#d8dcde] bg-white p-3.5">
      <div className="text-xs font-semibold text-[#68737d]">{label}</div>
      <div className="mt-1 flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
        <span className="text-[26px] font-semibold leading-none tabular-nums text-[#333333]">{value}</span>
        {extra}
      </div>
    </div>
  );
}

function PeriodLabel({ text }: { text: string }) {
  const [a, b] = text.split('–');
  if (b === undefined) return <>{text}</>;
  return (
    <span className="inline-flex items-center">
      <span className="inline-block w-[3.1em] text-right">{a}</span>
      <span className="px-1 text-[#68737d]">–</span>
      <span className="inline-block w-[3.1em]">{b}</span>
    </span>
  );
}

function Card({ title, children, right, className = '' }: { title: string; children: React.ReactNode; right?: React.ReactNode; className?: string }) {
  return (
    <div className={`rounded border border-[#d8dcde] bg-white ${className}`}>
      <h2 className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e9ebed] px-4 py-3.5 text-sm font-semibold text-[#333333]">
        {title}
        {right}
      </h2>
      <div className="p-4">{children}</div>
    </div>
  );
}

function LegendDot({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: color }} /> {label}
    </span>
  );
}

function niceMax(v: number): number {
  if (v <= 4) return 4;
  const pow = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / pow;
  const nice = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return nice * pow;
}

function topRounded(x: number, y: number, w: number, h: number, r: number): string {
  const rr = Math.min(r, w / 2, h);
  return `M${x},${y + h} V${y + rr} Q${x},${y} ${x + rr},${y} H${x + w - rr} Q${x + w},${y} ${x + w},${y + rr} V${y + h} Z`;
}

function StackedColumns({ data }: { data: Activity }) {
  const { ref, width } = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const H = 300;
  const PAD = { top: 10, right: 8, bottom: 24, left: 30 };
  const items = data.items;
  const n = items.length;
  const yMax = niceMax(Math.max(1, ...items.map((d) => d.posts + d.comments)));
  const plotW = Math.max(0, width - PAD.left - PAD.right);
  const plotH = H - PAD.top - PAD.bottom;
  const step = n > 0 ? plotW / n : 0;
  const barW = Math.max(3, Math.min(28, step * 0.7));
  const yOf = (v: number) => PAD.top + plotH - (v / yMax) * plotH;
  const labelEvery = Math.max(1, Math.ceil(n / 8));
  const ticks = [0, 1, 2, 3, 4].map((i) => (yMax / 4) * i);
  const hovered = hover !== null ? items[hover] : null;

  return (
    <div ref={ref} className="relative w-full" style={{ height: H }}>
      {width > 0 && (
        <svg width={width} height={H} role="img" aria-label="Posts and comments, stacked columns" style={{ fontVariantNumeric: 'tabular-nums' }}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={width - PAD.right} y1={yOf(t)} y2={yOf(t)} stroke={COLOR_GRID} />
              <text x={PAD.left - 6} y={yOf(t) + 4} textAnchor="end" fontSize={11} fill={COLOR_MUTED}>
                {Number.isInteger(t) ? t : t.toFixed(1)}
              </text>
            </g>
          ))}
          {items.map((d, i) => {
            const cx = PAD.left + step * i + step / 2;
            const x = cx - barW / 2;
            const hPosts = (d.posts / yMax) * plotH;
            const hComments = (d.comments / yMax) * plotH;
            return (
              <g key={d.start}>
                {d.posts > 0 && (
                  <path
                    d={d.comments > 0 ? `M${x},${yOf(d.posts)} h${barW} v${hPosts} h${-barW} Z` : topRounded(x, yOf(d.posts), barW, hPosts, 4)}
                    fill={COLOR_POSTS}
                    stroke={COLOR_SURFACE}
                    strokeWidth={2}
                  />
                )}
                {d.comments > 0 && (
                  <path d={topRounded(x, yOf(d.posts + d.comments), barW, hComments, 4)} fill={COLOR_COMMENTS} stroke={COLOR_SURFACE} strokeWidth={2} />
                )}
                {i % labelEvery === 0 && (
                  <text x={cx} y={H - 6} textAnchor="middle" fontSize={11} fill={COLOR_MUTED}>
                    {bucketLabel(data.bucket as never, d.start, d.end)}
                  </text>
                )}
                <rect
                  x={PAD.left + step * i}
                  y={PAD.top}
                  width={step}
                  height={plotH}
                  fill={hover === i ? 'rgba(0,0,0,0.04)' : 'transparent'}
                  onMouseEnter={() => setHover(i)}
                  onMouseLeave={() => setHover((h) => (h === i ? null : h))}
                  data-testid={`bucket-${d.start}`}
                />
              </g>
            );
          })}
        </svg>
      )}
      {hovered && hover !== null && (
        <div
          className="pointer-events-none absolute z-10 rounded border border-[#d8dcde] bg-white px-3 py-2 text-xs shadow-md"
          style={{ top: 8, left: Math.min(Math.max(PAD.left + step * hover + step / 2 + 12, 0), Math.max(0, width - 170)) }}
          role="tooltip"
        >
          <div className="mb-1 font-semibold text-[#333333]">{bucketLabel(data.bucket as never, hovered.start, hovered.end)}</div>
          <div className="flex items-center gap-2 text-[#333333]">
            <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: COLOR_POSTS }} />
            <span className="text-[#68737d]">Posts</span>
            <b className="ml-auto pl-3">{hovered.posts}</b>
          </div>
          <div className="flex items-center gap-2 text-[#333333]">
            <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: COLOR_COMMENTS }} />
            <span className="text-[#68737d]">Comments</span>
            <b className="ml-auto pl-3">{hovered.comments}</b>
          </div>
        </div>
      )}
    </div>
  );
}

const MODES: { value: ActivityMode; label: string }[] = [
  { value: 'week', label: 'Week' },
  { value: 'month', label: 'Month' },
  { value: 'year', label: 'Year' },
  { value: 'custom', label: 'Custom' },
];

const btn = 'rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-40';

function ActivityCard() {
  const today = useMemo(() => todayVn(), []);
  const [mode, setMode] = useState<ActivityMode>('week');
  const [anchor, setAnchor] = useState(today);
  const [customFrom, setCustomFrom] = useState('');
  const [customTo, setCustomTo] = useState('');

  const range = useMemo(() => {
    if (mode !== 'custom') return rangeFor(mode, anchor);
    return customFrom && customTo && customFrom <= customTo ? customRange(customFrom, customTo) : null;
  }, [mode, anchor, customFrom, customTo]);

  const query = useOverviewActivity(range ?? rangeFor('week', today));
  const data = range ? query.data : undefined;
  const containsToday = range ? range.from <= today && today <= range.to : false;

  return (
    <Card
      title="Posts and comments"
      right={
        <div className="flex flex-wrap items-center gap-2 font-normal">
          <div role="group" aria-label="Chart range" className="inline-flex overflow-hidden rounded border border-[#d8dcde]">
            {MODES.map((m) => (
              <button
                key={m.value}
                type="button"
                aria-pressed={mode === m.value}
                onClick={() => {
                  setMode(m.value);
                  if (m.value !== 'custom') setAnchor(today);
                }}
                className={`px-3 py-1.5 text-xs font-medium ${mode === m.value ? 'bg-[#333333] text-white' : 'bg-white text-[#333333] hover:bg-[#f8f9f9]'}`}
              >
                {m.label}
              </button>
            ))}
          </div>
          {mode === 'custom' ? (
            <>
              <input type="date" aria-label="Chart from date" value={customFrom} max={customTo || undefined} onChange={(e) => setCustomFrom(e.target.value)} className="rounded border border-[#d8dcde] px-2 py-1 text-xs" />
              <span className="text-xs text-[#68737d]">to</span>
              <input type="date" aria-label="Chart to date" value={customTo} min={customFrom || undefined} onChange={(e) => setCustomTo(e.target.value)} className="rounded border border-[#d8dcde] px-2 py-1 text-xs" />
            </>
          ) : (
            <div className="flex items-center gap-1.5">
              <button type="button" className={btn} aria-label="Previous period" onClick={() => setAnchor((a) => shiftAnchor(mode, a, -1))}>
                ←
              </button>
              <span className="min-w-[110px] text-center text-xs font-semibold text-[#333333]">{range && rangeTitle(mode, range)}</span>
              <button type="button" className={btn} aria-label="Next period" disabled={containsToday} onClick={() => setAnchor((a) => shiftAnchor(mode, a, 1))}>
                →
              </button>
            </div>
          )}
        </div>
      }
    >
      <div className="mb-2 flex items-center gap-4 text-xs text-[#333333]">
        <LegendDot color={COLOR_POSTS} label="Posts" />
        <LegendDot color={COLOR_COMMENTS} label="Comments" />
        {range && data && (
          <span className="ml-auto text-[#68737d]">
            {data.items.length} {data.bucket === 'day' ? 'days' : data.bucket === 'month' ? 'months' : data.bucket === 'year' ? 'years' : 'weeks'}
          </span>
        )}
      </div>

      {mode === 'custom' && !range && (
        <div className="py-16 text-center text-xs text-[#68737d]">Pick a start and an end date to see the chart.</div>
      )}
      {range && query.error && !data && <ErrorState error={query.error} onRetry={() => query.refetch()} />}
      {range && !data && !query.error && <Skeleton className="h-60 w-full" />}
      {data && (
        <>
          <StackedColumns data={data} />
          <details className="mt-3 text-xs text-[#68737d]">
            <summary className="cursor-pointer font-medium text-[#1f73b7]">View as table</summary>
            <div className="mt-2 max-h-[220px] overflow-auto">
              <table className="w-full border-collapse text-left tabular-nums">
                <thead>
                  <tr className="border-b border-[#e9ebed]">
                    <th className="py-1 pr-3 font-semibold">Period</th>
                    <th className="py-1 pr-3 font-semibold">Posts</th>
                    <th className="py-1 pr-3 font-semibold">Comments</th>
                    <th className="py-1 font-semibold">Removed</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((d) => (
                    <tr key={d.start} className="border-b border-[#f1f2f3] text-[#333333]">
                      <td className="py-1 pr-3"><PeriodLabel text={bucketLabel(data.bucket as never, d.start, d.end)} /></td>
                      <td className="py-1 pr-3">{d.posts}</td>
                      <td className="py-1 pr-3">{d.comments}</td>
                      <td className="py-1">{d.removed}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </Card>
  );
}

type Seg = { label: string; value: number; color: string };
type BarRow = { name: string; segments: Seg[] };

function HorizontalBars({ rows, empty, name }: { rows: BarRow[]; empty: string; name: string }) {
  const [hover, setHover] = useState<{ i: number; top: number; bottom: number; left: number } | null>(null);
  if (rows.length === 0) return <div className="py-10 text-center text-xs text-[#68737d]">{empty}</div>;
  const totals = rows.map((r) => r.segments.reduce((a, s) => a + s.value, 0));
  const max = Math.max(1, ...totals);
  const grand = Math.max(1, totals.reduce((a, b) => a + b, 0));
  const h = hover ? rows[hover.i] : null;
  const flip = hover ? hover.bottom + 150 > (typeof window !== 'undefined' ? window.innerHeight : 800) : false;
  return (
    <>
      <ul className="space-y-2.5" aria-label={name} onMouseLeave={() => setHover(null)}>
        {rows.map((r, i) => (
          <li
            key={r.name}
            className={`grid grid-cols-[120px_1fr_32px] items-center gap-3 rounded px-1 py-0.5 text-[13px] ${hover?.i === i ? 'bg-[#f8f9f9]' : ''}`}
            onMouseEnter={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              setHover({ i, top: rect.top, bottom: rect.bottom, left: rect.left });
            }}
          >
            <span className="truncate text-[#333333]">{r.name}</span>
            <span className="flex h-[18px]" style={{ width: `${Math.max(2, (totals[i] / max) * 100)}%` }}>
              {r.segments
                .filter((s) => s.value > 0)
                .map((s, k, arr) => (
                  <span
                    key={s.label}
                    className={`block h-full ${k === arr.length - 1 ? 'rounded-r' : ''}`}
                    style={{ flexGrow: s.value, background: s.color, marginRight: k < arr.length - 1 ? 2 : 0 }}
                  />
                ))}
            </span>
            <b className="text-right font-semibold tabular-nums text-[#333333]">{totals[i]}</b>
          </li>
        ))}
      </ul>
      {hover && h && (
        <div
          role="tooltip"
          className="pointer-events-none fixed z-50 min-w-[170px] rounded border border-[#d8dcde] bg-white px-3 py-2 text-xs shadow-md"
          style={{ left: hover.left + 130, ...(flip ? { bottom: window.innerHeight - hover.top + 4 } : { top: hover.bottom + 4 }) }}
        >
          <div className="mb-1 font-semibold text-[#333333]">{h.name}</div>
          {h.segments.map((s) => (
            <div key={s.label} className="flex items-center gap-2 text-[#333333]">
              <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} />
              <span className="text-[#68737d]">{s.label}</span>
              <b className="ml-auto pl-3 tabular-nums">{s.value}</b>
            </div>
          ))}
          <div className="mt-1 border-t border-[#e9ebed] pt-1 text-[#68737d]">
            {Math.round((totals[hover.i] / grand) * 100)}% of all in this list
          </div>
        </div>
      )}
    </>
  );
}

function AttentionCard({ stats }: { stats: Stats }) {
  const waiting = stats.open_requests;
  const hours = stats.oldest_open_request_hours;
  const waitText =
    hours === null || hours === undefined ? null : hours < 1 ? 'under 1 hour' : hours < 48 ? `${Math.floor(hours)} hours` : `${Math.floor(hours / 24)} days`;
  return (
    <Link href="/admins/requests" className="block rounded border border-[#d8dcde] bg-white px-4 py-3.5 hover:bg-[#f8f9f9]">
      <div className="flex items-center justify-between gap-3">
        <div className="text-sm font-semibold text-[#333333]">Needs attention</div>
        <span className="shrink-0 text-xs font-medium text-[#1f73b7]">Open requests →</span>
      </div>
      <div className="mt-1 text-[13px] text-[#333333]">
        {waiting === 0 ? (
          <span className="text-[#68737d]">No requests are waiting for a reply.</span>
        ) : (
          <>
            <b>{waiting}</b> {waiting === 1 ? 'request is' : 'requests are'} waiting for a reply
            {waitText ? <>, the oldest for <b>{waitText}</b></> : null}.
          </>
        )}
      </div>
    </Link>
  );
}

export function OverviewDashboard() {
  const [days, setDays] = useState<OverviewStatsDays>(7);
  const query = useOverviewStats(days);
  const stats = query.data;
  const period = PERIODS.find((p) => p.value === days) ?? PERIODS[1];

  return (
    <section aria-label="Community dashboard" className="mb-5 space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-[#333333]">Summary · {period.title}</h2>
        <div role="group" aria-label="Period" className="inline-flex overflow-hidden rounded border border-[#d8dcde] bg-white">
          {PERIODS.map((p) => (
            <button
              key={p.value}
              type="button"
              aria-pressed={days === p.value}
              onClick={() => setDays(p.value)}
              className={`px-3 py-1.5 text-xs font-medium ${days === p.value ? 'bg-[#333333] text-white' : 'text-[#333333] hover:bg-[#f8f9f9]'}`}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {query.error && !stats && <ErrorState error={query.error} onRetry={() => query.refetch()} />}
      {!stats && !query.error && <Skeleton className="h-28 w-full" />}

      {stats && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <KpiCard label="Posts" value={stats.current.posts} extra={<Delta cur={stats.current.posts} prev={stats.previous.posts} />} />
          <KpiCard label="Comments" value={stats.current.comments} extra={<Delta cur={stats.current.comments} prev={stats.previous.comments} />} />
          <KpiCard label="Removed" value={stats.current.removed} extra={<Delta cur={stats.current.removed} prev={stats.previous.removed} />} />
          <KpiCard
            label="Open requests"
            value={stats.open_requests}
            extra={
              <>
                <span className="text-xs tabular-nums text-[#68737d]">{stats.current.requests} received</span>
                <Delta cur={stats.current.requests} prev={stats.previous.requests} />
              </>
            }
          />
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <div className="lg:col-span-2 lg:row-span-3 [&>div]:h-full">
          <ActivityCard />
        </div>
        {stats && (
          <>
            <AttentionCard stats={stats} />
            <Card title={`Removed by reason · ${period.title}`}>
              <HorizontalBars
                name="Removed content by reason"
                empty="Nothing was removed in this period."
                rows={stats.removed_by_reason.map((r) => ({
                  name: r.label,
                  segments: [{ label: r.label, value: r.count, color: REASON_COLORS[r.reason] ?? REASON_COLORS.other }],
                }))}
              />
            </Card>
            <Card
              title={`Most active topics · ${period.title}`}
              right={
                <span className="flex items-center gap-3 text-xs font-normal text-[#333333]">
                  <LegendDot color={COLOR_POSTS} label="Posts" />
                  <LegendDot color={COLOR_COMMENTS} label="Comments" />
                </span>
              }
            >
              <HorizontalBars
                name="Most active topics"
                empty="No activity in this period."
                rows={stats.top_topics.map((t) => ({
                  name: t.name,
                  segments: [
                    { label: 'Posts', value: t.posts, color: COLOR_POSTS },
                    { label: 'Comments', value: t.comments, color: COLOR_COMMENTS },
                  ],
                }))}
              />
            </Card>
          </>
        )}
      </div>
    </section>
  );
}
