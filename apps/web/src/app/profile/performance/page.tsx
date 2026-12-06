'use client';

import React, { useMemo, useState } from 'react';

import { type PerformanceResponse, usePerformance } from '@/lib/api/queries/profile';

import { PerformanceChart } from './performance-chart';
import { RangeSlider } from './range-slider';
import { fillDays, formatDay, sumRange } from './series';

type Series = PerformanceResponse['simulated'];

const ROW_LABEL: Record<string, string> = {
  displayed_period: 'Displayed Period',
  yesterday: 'Yesterday',
  current_period: 'Current period',
  previous_period: 'Previous period',
  year_to_date: 'Year to date',
  total: 'Total',
};

const fmtRange = (start: string, end: string) =>
  start === end ? formatDay(start) : `${formatDay(start)} - ${formatDay(end)}`;

function SeriesCard({ title, series, from, to, color }: {
  title: string; series: Series; from: string; to: string; color: string;
}) {
  const days = useMemo(() => fillDays(series.by_day, from, to), [series.by_day, from, to]);
  const [view, setView] = useState<[number, number] | null>(null);
  const last = Math.max(0, days.length - 1);
  const start = view ? Math.min(view[0], last) : 0;
  const end = view ? Math.min(view[1], last) : last;

  const rows = series.summary.map((row) =>
    row.key === 'displayed_period'
      ? {
          ...row,
          start: days[start]?.date ?? row.start,
          end: days[end]?.date ?? row.end,
          count: sumRange(days, start, end),
        }
      : row,
  );

  return (
    <section aria-label={title} className="rounded-sm bg-white p-6">
      <h2 className="border-b border-[#e5e7eb] pb-3 text-2xl text-[#333]">{title}</h2>
      <div className="mt-4">
        <PerformanceChart data={days} color={color} label={title} range={[start, end]} />
        <div className="mt-2">
          <RangeSlider
            length={days.length}
            value={[start, end]}
            onChange={(s, e) => setView([s, e])}
            onReset={() => setView(null)}
          />
        </div>
      </div>
      <table className="mt-4 w-full text-sm">
        <tbody>
          {rows.map((row, i) => (
            <tr key={row.key} data-row={row.key} className={i % 2 === 0 ? 'bg-[#eceff1]' : ''}>
              <th scope="row" className="px-2 py-2 text-left font-normal text-[#333]">{ROW_LABEL[row.key]}</th>
              <td className="px-2 py-2 text-[#90a4ae]">{fmtRange(row.start, row.end)}</td>
              <td className="px-2 py-2 text-right font-semibold text-[#333]">
                <span>{row.count}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export default function PerformancePage() {
  const { data, error, isLoading } = usePerformance();

  if (isLoading) return <p className="text-white">Loading…</p>;
  if (error || !data) {
    return (
      <p role="alert" className="rounded-sm bg-white p-4 text-red-600">
        {error instanceof Error ? error.message : 'Could not load performance'}
      </p>
    );
  }
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <SeriesCard title="Submitted Alphas" series={data.submitted} from={data.from_date} to={data.to_date} color="#66bb6a" />
      <SeriesCard title="Simulated Alphas" series={data.simulated} from={data.from_date} to={data.to_date} color="#ffb74d" />
    </div>
  );
}
