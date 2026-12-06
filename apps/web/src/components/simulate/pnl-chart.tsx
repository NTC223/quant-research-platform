'use client';

import React, { useEffect, useRef } from 'react';
import { createChart, LineSeries, type IChartApi } from 'lightweight-charts';

export interface PnlChartData {
  sharpe?: number | null;
  returns?: number | null;
  max_drawdown?: number | null;
  yearly_metrics?: Record<string, unknown> | null;
  daily_returns?: { dates?: string[]; values?: number[] } | Record<string, unknown> | null;
}

export interface PnlChartProps {
  result: PnlChartData;
  hideMetricsBar?: boolean;
  hideHeader?: boolean;
  testPeriodYears?: number;
  revealed?: boolean;
  metric?: 'PnL' | 'Sharpe' | 'Turnover';
}

const SHARPE_MIN_OBS = 50;

export function buildSharpeSeries(result: PnlChartData): { date: string; pnl: number }[] {
  const raw = result?.daily_returns as { dates?: string[]; values?: number[] } | undefined;
  const dates = Array.isArray(raw?.dates) ? raw.dates : [];
  const values = Array.isArray(raw?.values) ? raw.values : [];
  const out: { date: string; pnl: number }[] = [];
  let n = 0;
  let mean = 0;
  let m2 = 0;
  for (let i = 0; i < dates.length; i++) {
    const x = values[i] ?? 0;
    n += 1;
    const delta = x - mean;
    mean += delta / n;
    m2 += delta * (x - mean);
    if (n < SHARPE_MIN_OBS) continue;
    const sd = Math.sqrt(m2 / (n - 1));
    out.push({ date: dates[i], pnl: sd > 0 ? (mean / sd) * Math.sqrt(252) : 0 });
  }
  return out;
}

export function buildTurnoverSeries(result: PnlChartData): { date: string; pnl: number }[] {
  const daily = result?.daily_returns as { dates?: string[]; turnover?: (number | null)[] } | undefined;
  if (Array.isArray(daily?.dates) && Array.isArray(daily?.turnover)) {
    const t = daily.turnover;
    const pts: { date: string; pnl: number }[] = [];
    daily.dates.forEach((date, i) => {
      const v = t[i];
      if (typeof v === 'number' && Number.isFinite(v)) pts.push({ date, pnl: v * 100 });
    });
    if (pts.length > 0) return pts;
  }
  const ym = (result?.yearly_metrics ?? {}) as Record<string, { turnover?: number | null }>;
  const raw = result?.daily_returns as { dates?: string[] } | undefined;
  const dates = Array.isArray(raw?.dates) ? raw.dates : [];
  const lastOfYear = new Map<string, string>();
  for (const d of dates) lastOfYear.set(yearOf(d), d);
  return Object.entries(ym)
    .filter(([y, m]) => lastOfYear.has(y) && typeof m?.turnover === 'number')
    .map(([y, m]) => ({ date: lastOfYear.get(y)!, pnl: (m.turnover as number) * 100 }))
    .sort((a, b) => a.date.localeCompare(b.date));
}

const TRAIN_COLOR = '#59cdd5';
const TEST_COLOR = '#e57500';

function yearOf(date: string): string {
  return date.slice(0, 4);
}

export function splitPnlSeriesByTestPeriod(
  series: { date: string; pnl: number }[],
  testPeriodYears: number
): { train: { date: string; pnl: number }[]; test: { date: string; pnl: number }[] } {
  if (!testPeriodYears || testPeriodYears <= 0 || series.length === 0) {
    return { train: series, test: [] };
  }
  const years = Array.from(new Set(series.map((d) => yearOf(d.date)))).sort();
  const testYears = new Set(years.slice(-testPeriodYears));
  const boundaryIndex = series.findIndex((d) => testYears.has(yearOf(d.date)));
  if (boundaryIndex === -1) {
    return { train: series, test: [] };
  }
  if (boundaryIndex === 0) {
    return { train: [], test: series };
  }
  return { train: series.slice(0, boundaryIndex + 1), test: series.slice(boundaryIndex) };
}

function formatPercent(val: number | null | undefined): string {
  if (val === null || val === undefined || isNaN(val)) return '0.00%';
  return `${(val * 100).toFixed(2)}%`;
}

function formatSharpe(val: number | null | undefined): string {
  if (val === null || val === undefined || isNaN(val)) return '0.00';
  return val.toFixed(2);
}

export function buildPnlSeries(result: PnlChartData): { date: string; pnl: number }[] {
  const raw = result?.daily_returns as { dates?: string[]; values?: number[] } | undefined;
  const dates = Array.isArray(raw?.dates) ? raw.dates : [];
  const values = Array.isArray(raw?.values) ? raw.values : [];

  let cumul = 0;
  return dates.map((date, idx) => {
    cumul += values[idx] ?? 0;
    return { date, pnl: cumul };
  });
}

export function PnlChart({ result, hideMetricsBar, hideHeader, testPeriodYears = 0, revealed = false, metric = 'PnL' }: PnlChartProps) {
  const chartData =
    metric === 'Sharpe' ? buildSharpeSeries(result) : metric === 'Turnover' ? buildTurnoverSeries(result) : buildPnlSeries(result);
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || chartData.length === 0) return;

    const canvasProbe = document.createElement('canvas');
    if (typeof canvasProbe.getContext !== 'function' || !canvasProbe.getContext('2d')) {
      return;
    }

    const chart = createChart(el, {
      width: el.clientWidth,
      height: el.clientHeight,
      layout: {
        background: { color: '#ffffff' },
        textColor: '#7b8292',
        fontSize: 9,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: '#f0f0f0' },
        horzLines: { color: '#f0f0f0' },
      },
      rightPriceScale: { visible: false },
      leftPriceScale: { visible: false },
      timeScale: {
        borderColor: '#d5dae4',
        lockVisibleTimeRangeOnResize: true,
        rightOffset: 0,
        fixLeftEdge: true,
        fixRightEdge: true,
      },
    });
    chartRef.current = chart;

    const { train, test } = splitPnlSeriesByTestPeriod(chartData, testPeriodYears);
    const hasTestSplit = test.length > 0;
    const trainPoints = hasTestSplit && !revealed ? train.slice(0, -1) : train;

    const trainSeries = chart.addSeries(LineSeries, {
      color: TRAIN_COLOR,
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: !(hasTestSplit && revealed),
    });
    const rawDates = (result?.daily_returns as { dates?: string[] } | undefined)?.dates;
    const allDates = Array.isArray(rawDates) ? rawDates : [];
    const firstDate = chartData[0]?.date ?? '';
    const lastDate = chartData[chartData.length - 1]?.date ?? '';
    const leadingGap = allDates.filter((d) => d < firstDate).map((time) => ({ time }));
    const showsTestSeries = hasTestSplit && revealed;
    const trailingLimit = hasTestSplit && !revealed ? (trainPoints[trainPoints.length - 1]?.date ?? '') : '\uffff';
    const trailingGap = allDates.filter((d) => d > lastDate && d <= trailingLimit).map((time) => ({ time }));
    trainSeries.setData([
      ...leadingGap,
      ...trainPoints.map((d) => ({ time: d.date, value: d.pnl })),
      ...(showsTestSeries ? [] : trailingGap),
    ]);

    if (hasTestSplit && revealed) {
      const testSeries = chart.addSeries(LineSeries, {
        color: TEST_COLOR,
      lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: true,
      });
      testSeries.setData([
        ...test.map((d) => ({ time: d.date, value: d.pnl })),
        ...trailingGap,
      ]);
    }
    el.style.position = 'relative';
    const overlay = document.createElement('div');
    overlay.setAttribute('data-testid', 'pnl-chart-axis');
    overlay.style.cssText = 'position:absolute;inset:0;pointer-events:none;z-index:2;overflow:hidden';
    el.appendChild(overlay);
    const fmt = (v: number): string => {
      if (metric === 'Turnover') return `${v.toFixed(1)}%`;
      if (metric === 'Sharpe') return v.toFixed(2);
      const a = Math.abs(v);
      if (a >= 1e3) return `${Math.round(v / 1e3).toLocaleString('en-US')}K`;
      return v.toFixed(0);
    };
    const updateLabels = () => {
      const h = el.clientHeight;
      const top = trainSeries.coordinateToPrice(0);
      const bottom = trainSeries.coordinateToPrice(h);
      overlay.replaceChildren();
      if (top === null || bottom === null || top === bottom) return;
      const hi = Math.max(top, bottom);
      const lo = Math.min(top, bottom);
      const raw = (hi - lo) / 5;
      const mag = 10 ** Math.floor(Math.log10(raw));
      const step = ([1, 2, 5, 10].find((m) => m * mag >= raw) ?? 10) * mag;
      for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
        const y = trainSeries.priceToCoordinate(v);
        if (y === null || y < 8 || y > h - 16) continue;
        const label = document.createElement('span');
        label.textContent = fmt(v);
        label.style.cssText = `position:absolute;left:4px;top:${y - 14}px;font-size:12px;color:#7b8292;line-height:1;background:rgba(255,255,255,0.7);padding:0 2px`;
        overlay.appendChild(label);
      }
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(updateLabels);
    chart.timeScale().fitContent();
    updateLabels();
    const raf = requestAnimationFrame(() => {
      const w = el.clientWidth;
      if (w > 0) chart.applyOptions({ width: w, height: el.clientHeight });
      chart.timeScale().fitContent();
      updateLabels();
    });

    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      const { width, height } = entry.contentRect;
      if (width > 0 && height > 0) {
        chart.applyOptions({ width, height });
        chart.timeScale().fitContent();
        updateLabels();
      }
    });
    observer.observe(el);

    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
      overlay.remove();
      chart.remove();
      chartRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(chartData), testPeriodYears, revealed, metric]);

  return (
    <div
      data-testid="pnl-chart"
      className="flex flex-col rounded-lg border bg-card text-card-foreground shadow-sm"
    >
      {!hideHeader && (
        <div className="flex items-center justify-between border-b px-4 py-3">
          <h3 className="text-base font-semibold tracking-tight">Chart</h3>
          <select
            value="PnL"
            onChange={() => {}}
            aria-label="Chart metric"
            className="rounded border bg-background px-3 py-1.5 text-sm font-medium"
          >
            <option value="PnL">PnL</option>
          </select>
        </div>
      )}

      <div className="h-80 w-full p-4">
        {chartData.length === 0 ? (
          <div className="flex h-full w-full items-center justify-center text-sm text-muted-foreground">
            No chart data available
          </div>
        ) : (
          <div ref={containerRef} className="h-full w-full min-w-0 overflow-hidden" />
        )}
      </div>

      {!hideMetricsBar && (
        <div className="grid grid-cols-3 border-t bg-muted/30 px-4 py-4 text-center">
          <div className="space-y-0.5">
            <div className="text-xs font-medium text-muted-foreground">Return</div>
            <div data-testid="metric-returns" className="text-xl font-bold">
              {formatPercent(result?.returns)}
            </div>
          </div>
          <div className="space-y-0.5">
            <div className="text-xs font-medium text-muted-foreground">Max DD</div>
            <div data-testid="metric-maxdd" className="text-xl font-bold">
              {formatPercent(result?.max_drawdown)}
            </div>
          </div>
          <div className="space-y-0.5">
            <div className="text-xs font-medium text-muted-foreground">Sharpe</div>
            <div data-testid="metric-sharpe" className="text-xl font-bold">
              {formatSharpe(result?.sharpe)}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
