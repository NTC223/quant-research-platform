import { act, render, screen } from '@testing-library/react';
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

type CrosshairParam = {
  time?: string;
  point?: { x: number; y: number };
  seriesData: Map<unknown, { value: number }>;
};

const h = vi.hoisted(() => ({
  crosshair: null as null | ((p: unknown) => void),
  series: { setData: vi.fn() },
  timeScale: { fitContent: vi.fn(), setVisibleLogicalRange: vi.fn() },
  chart: {
    addSeries: vi.fn(),
    timeScale: vi.fn(),
    applyOptions: vi.fn(),
    remove: vi.fn(),
    subscribeCrosshairMove: vi.fn(),
    unsubscribeCrosshairMove: vi.fn(),
  },
  createChart: vi.fn(),
}));

vi.mock('lightweight-charts', () => ({
  createChart: h.createChart,
  HistogramSeries: 'HistogramSeries',
}));

import { PerformanceChart } from './performance-chart';

const DAYS = [
  { date: '2026-10-01', count: 0 },
  { date: '2026-10-02', count: 5 },
  { date: '2026-10-03', count: 2 },
  { date: '2026-10-04', count: 0 },
  { date: '2026-10-05', count: 7 },
];

function hover(p: Partial<CrosshairParam>) {
  act(() => h.crosshair!({ seriesData: new Map(), ...p }));
}

beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({} as CanvasRenderingContext2D);
  h.crosshair = null;
  h.series.setData.mockReset();
  h.timeScale.fitContent.mockReset();
  h.timeScale.setVisibleLogicalRange.mockReset();
  h.chart.addSeries.mockReset().mockReturnValue(h.series);
  h.chart.timeScale.mockReset().mockReturnValue(h.timeScale);
  h.chart.applyOptions.mockReset();
  h.chart.remove.mockReset();
  h.chart.unsubscribeCrosshairMove.mockReset();
  h.chart.subscribeCrosshairMove.mockReset().mockImplementation((cb: (p: unknown) => void) => {
    h.crosshair = cb;
  });
  h.createChart.mockReset().mockReturnValue(h.chart);
});

describe('PerformanceChart', () => {
  it('vẽ histogram đúng màu với đủ từng ngày, chỉ thanh trượt mới điều khiển zoom', () => {
    render(<PerformanceChart data={DAYS} color="#ffb74d" label="Simulated Alphas" range={[0, 4]} />);
    expect(h.createChart).toHaveBeenCalledTimes(1);
    const options = h.createChart.mock.calls[0][1];
    expect(options.handleScroll).toBe(false);
    expect(options.handleScale).toBe(false);
    expect(h.chart.addSeries).toHaveBeenCalledWith('HistogramSeries', expect.objectContaining({ color: '#ffb74d' }));
    expect(h.series.setData).toHaveBeenCalledWith(DAYS.map((d) => ({ time: d.date, value: d.count })));
  });

  it('nhãn trục hoành ghi tháng bằng chữ ("14. Sep"), mốc đầu năm chỉ hiện năm', () => {
    render(<PerformanceChart data={DAYS} color="#000" label="Simulated Alphas" range={[0, 4]} />);
    const fmt = h.createChart.mock.calls[0][1].timeScale.tickMarkFormatter as (
      time: unknown, type: number, locale: string,
    ) => string | null;
    expect(fmt('2026-09-14', 2, 'en-US')).toBe('14. Sep');
    expect(fmt({ year: 2026, month: 1, day: 5 }, 2, 'en-US')).toBe('5. Jan');
    expect(fmt('2026-01-01', 0, 'en-US')).toBe('2026');
    expect(fmt('2026-02-01', 1, 'en-US')).toBe('1. Feb');
    expect(fmt(undefined, 2, 'en-US')).toBeNull();
  });

  it('theo prop range: đặt vùng nhìn thấy theo chỉ số ngày, đổi range thì đặt lại', () => {
    const { rerender } = render(<PerformanceChart data={DAYS} color="#000" label="Simulated Alphas" range={[1, 3]} />);
    expect(h.timeScale.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: 0.5, to: 3.5 });
    rerender(<PerformanceChart data={DAYS} color="#000" label="Simulated Alphas" range={[0, 4]} />);
    expect(h.timeScale.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: -0.5, to: 4.5 });
    expect(h.createChart).toHaveBeenCalledTimes(1);
  });

  it('trục tung không bao giờ xuống dưới 0 và luôn có đỉnh nguyên >= 1', () => {
    render(<PerformanceChart data={DAYS} color="#000" label="Simulated Alphas" range={[0, 4]} />);
    const provider = h.chart.addSeries.mock.calls[0][1].autoscaleInfoProvider as (
      orig: () => unknown,
    ) => { priceRange: { minValue: number; maxValue: number } };
    const margins = { above: 0.1, below: 0 };
    expect(provider(() => ({ priceRange: { minValue: -3, maxValue: 0.4 }, margins })).priceRange).toEqual({
      minValue: 0, maxValue: 1,
    });
    expect(provider(() => ({ priceRange: { minValue: 0, maxValue: 7.2 }, margins })).priceRange).toEqual({
      minValue: 0, maxValue: 8,
    });
    expect(provider(() => null).priceRange).toEqual({ minValue: 0, maxValue: 1 });
  });

  it('rê chuột vào một ngày thì tooltip ghi rõ tên chuỗi, số lượng và ngày bằng chữ', () => {
    render(<PerformanceChart data={DAYS} color="#ffb74d" label="Simulated Alphas" range={[0, 4]} />);
    hover({ time: '2026-10-02', point: { x: 50, y: 20 }, seriesData: new Map([[h.series, { value: 5 }]]) });
    const tip = screen.getByTestId('chart-tooltip');
    expect(tip).toHaveTextContent('October 2, 2026');
    expect(tip).toHaveTextContent('Simulated Alphas: 5');
    expect(screen.getByTestId('chart-tooltip-label')).toHaveStyle({ color: '#ffb74d' });
    expect(tip).toHaveStyle({ borderColor: '#ffb74d' });
  });

  it('ngày 0 alpha vẫn hiện tooltip với số 0 (giống mẫu BRAIN)', () => {
    render(<PerformanceChart data={DAYS} color="#ffb74d" label="Submitted Alphas" range={[0, 4]} />);
    hover({ time: '2026-10-01', point: { x: 5, y: 5 }, seriesData: new Map([[h.series, { value: 0 }]]) });
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent('Submitted Alphas: 0');
  });

  it('time dạng BusinessDay {year, month, day} cũng ra đúng ngày', () => {
    render(<PerformanceChart data={DAYS} color="#000" label="Simulated Alphas" range={[0, 4]} />);
    hover({
      time: { year: 2026, month: 10, day: 2 } as unknown as string,
      point: { x: 5, y: 5 },
      seriesData: new Map([[h.series, { value: 5 }]]),
    });
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent('October 2, 2026');
  });

  it('không hiện tooltip khi con trỏ ra ngoài vùng vẽ hoặc ngày không có dữ liệu', () => {
    render(<PerformanceChart data={DAYS} color="#000" label="Simulated Alphas" range={[0, 4]} />);
    hover({ time: '2026-10-02', point: { x: 5, y: 5 }, seriesData: new Map([[h.series, { value: 5 }]]) });
    expect(screen.getByTestId('chart-tooltip')).toBeInTheDocument();
    hover({ time: '2026-10-02', point: { x: 5, y: 5 }, seriesData: new Map() });
    expect(screen.queryByTestId('chart-tooltip')).not.toBeInTheDocument();
    hover({ time: '2026-10-02', point: { x: 5, y: 5 }, seriesData: new Map([[h.series, { value: 5 }]]) });
    hover({});
    expect(screen.queryByTestId('chart-tooltip')).not.toBeInTheDocument();
  });

  it('gỡ chart và hủy đăng ký khi unmount', () => {
    const { unmount } = render(<PerformanceChart data={DAYS} color="#000" label="Simulated Alphas" range={[0, 4]} />);
    unmount();
    expect(h.chart.unsubscribeCrosshairMove).toHaveBeenCalled();
    expect(h.chart.remove).toHaveBeenCalledTimes(1);
  });

  it('không có dữ liệu thì không dựng chart', () => {
    render(<PerformanceChart data={[]} color="#000" label="Simulated Alphas" range={[0, 0]} />);
    expect(h.createChart).not.toHaveBeenCalled();
  });
});
