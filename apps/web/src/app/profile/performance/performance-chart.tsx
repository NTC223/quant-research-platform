'use client';

import {
  type AutoscaleInfo,
  createChart,
  HistogramSeries,
  type IChartApi,
  type MouseEventParams,
} from 'lightweight-charts';
import React, { useEffect, useRef, useState } from 'react';

import { type DayPoint, formatLongDay, formatTickLabel, toIsoDay } from './series';

interface Tip {
  x: number;
  y: number;
  flip: boolean;
  date: string;
  count: number;
}

export function PerformanceChart({
  data, color, label, range,
}: {
  data: DayPoint[];
  color: string;
  label: string;
  range: [number, number];
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const [tip, setTip] = useState<Tip | null>(null);
  const [from, to] = range;

  useEffect(() => {
    const el = containerRef.current;
    if (!el || data.length === 0) return;

    const probe = document.createElement('canvas');
    if (typeof probe.getContext !== 'function' || !probe.getContext('2d')) return;

    const chart = createChart(el, {
      width: el.clientWidth,
      height: el.clientHeight,
      layout: { background: { color: '#ffffff' }, textColor: '#7b8292', fontSize: 11, attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { color: '#f0f0f0' } },
      rightPriceScale: { borderColor: '#d5dae4' },
      timeScale: {
        borderColor: '#d5dae4',
        fixLeftEdge: true,
        fixRightEdge: true,
        tickMarkFormatter: (time: unknown, type: number) => {
          const iso = toIsoDay(time);
          return iso ? formatTickLabel(iso, type === 0) : null;
        },
      },
      handleScroll: false,
      handleScale: false,
      crosshair: {
        vertLine: { visible: false, labelVisible: false },
        horzLine: { visible: false, labelVisible: false },
      },
    });
    chartRef.current = chart;

    const series = chart.addSeries(HistogramSeries, {
      color,
      priceLineVisible: false,
      lastValueVisible: false,
      priceFormat: { type: 'price', precision: 0, minMove: 1 },
      autoscaleInfoProvider: (original: () => AutoscaleInfo | null): AutoscaleInfo => {
        const info = original();
        const top = Math.max(1, Math.ceil(info?.priceRange?.maxValue ?? 1));
        return { priceRange: { minValue: 0, maxValue: top }, margins: info?.margins };
      },
    });
    series.setData(data.map((d) => ({ time: d.date, value: d.count })));

    const onCrosshair = (p: MouseEventParams) => {
      const value = (p.seriesData.get(series) as { value?: number } | undefined)?.value;
      const date = toIsoDay(p.time);
      if (!p.point || !date || value === undefined) {
        setTip(null);
        return;
      }
      setTip({ x: p.point.x, y: p.point.y, flip: p.point.x > el.clientWidth / 2, date, count: value });
    };
    chart.subscribeCrosshairMove(onCrosshair);

    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      const { width, height } = entry.contentRect;
      if (width > 0 && height > 0) chart.applyOptions({ width, height });
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.unsubscribeCrosshairMove(onCrosshair);
      chart.remove();
      chartRef.current = null;
    };
  }, [data, color]);

  useEffect(() => {
    chartRef.current?.timeScale().setVisibleLogicalRange({ from: from - 0.5, to: to + 0.5 });
  }, [from, to, data, color]);

  return (
    <div className="relative h-[300px] w-full">
      <div ref={containerRef} className="h-full w-full" />
      {tip && (
        <div
          data-testid="chart-tooltip"
          className="pointer-events-none absolute z-10 whitespace-nowrap rounded-sm border bg-[#f7f7f7] px-3 py-2 text-center text-[13px] shadow"
          style={{
            borderColor: color,
            left: tip.flip ? tip.x - 12 : tip.x + 12,
            top: Math.max(0, tip.y - 56),
            transform: tip.flip ? 'translateX(-100%)' : undefined,
          }}
        >
          <div className="text-[#333]">{formatLongDay(tip.date)}</div>
          <div className="mt-0.5">
            <span data-testid="chart-tooltip-label" className="font-bold" style={{ color }}>
              {label}:
            </span>{' '}
            <span className="text-[#333]">{tip.count}</span>
          </div>
        </div>
      )}
    </div>
  );
}
